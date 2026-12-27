"""Checks on the restored files. Bad data gives a failed Check, not an exception."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from restore_drill.sample import sha256

CLOCK_SKEW_HOURS = 0.25


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def check_restored_files(root: Path, max_age_hours: float) -> list[Check]:
    files = list_files(root)
    databases = [path for path in files if is_regular(path) and is_database(path)]
    json_lines = [path for path in files if is_regular(path) and path.suffix == ".jsonl"]
    return [
        # First, because SQLite may change files next to a database when it opens it.
        check_manifest(files, max_age_hours),
        check_each("databases", databases, database_problem),
        check_each("json_lines", json_lines, json_lines_problem),
    ]


def list_files(root: Path) -> list[Path]:
    """Make the files readable and list them. Links are listed but not followed."""
    files = []
    for folder, subfolders, names in root.walk():
        # The restore also brings back permissions. A read-only folder would stop SQLite,
        # which may have to create helper files next to a database.
        for name in subfolders:
            (folder / name).chmod(0o700)
        for name in names:
            path = folder / name
            if is_regular(path):
                path.chmod(0o600)
            files.append(path)
    return files


def is_regular(path: Path) -> bool:
    # A link could lead to the live data, and reading a named pipe would never end.
    return not path.is_symlink() and path.is_file()


def is_database(path: Path) -> bool:
    with path.open("rb") as file:
        return path.suffix == ".db" or file.read(16) == b"SQLite format 3\0"


def check_age(name: str, time: datetime, max_age_hours: float) -> Check:
    age_hours = (datetime.now(UTC) - time).total_seconds() / 3600
    if age_hours < -CLOCK_SKEW_HOURS:
        # It would look fresh until that date, even if backups stopped today.
        return Check(name, False, "dated in the future")
    detail = f"{age_hours:.1f} hours old, limit {max_age_hours:g}"
    return Check(name, age_hours <= max_age_hours, detail)


def check_manifest(files: list[Path], max_age_hours: float) -> Check:
    """Compare the restored files with the names, sizes and hashes in manifest.json."""
    manifests = [path for path in files if path.name == "manifest.json" and is_regular(path)]
    # The data may hold other files with this name, so take the one nearest to the top.
    top = min((len(path.parts) for path in manifests), default=0)
    manifests = [path for path in manifests if len(path.parts) == top]
    if len(manifests) != 1:
        return Check("manifest", False, f"expected one manifest.json, found {len(manifests)}")
    try:
        manifest = json.loads(manifests[0].read_text())
        age = check_age("manifest", datetime.fromisoformat(manifest["created"]), max_age_hours)
        expected = {
            name: (entry["size"], entry["sha256"]) for name, entry in manifest["files"].items()
        }
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return Check("manifest", False, "manifest.json is not a valid manifest")
    if not expected:
        return Check("manifest", False, "manifest.json lists no files")

    # An old manifest means that the data is old, even in a new snapshot.
    problems = [] if age.ok else [f"manifest.json: {age.detail}"]
    # Names are compared with this list and never opened directly, so a name such as
    # /srv/shop.db cannot lead out of the restored folder.
    restored = {
        path.relative_to(manifests[0].parent, walk_up=True).as_posix(): path
        for path in files
        if path != manifests[0]
    }
    problems += [f"{name}: missing" for name in expected if name not in restored]
    for name, path in restored.items():
        if name not in expected:
            problems.append(f"{name}: not in the manifest")
            continue
        size, digest = expected[name]
        if not is_regular(path):
            problems.append(f"{name}: not a regular file")
        elif path.stat().st_size != size:
            problems.append(f"{name}: size is {path.stat().st_size}, expected {size}")
        elif sha256(path) != digest:
            problems.append(f"{name}: sha256 differs")
    return Check("manifest", not problems, "; ".join(problems) or f"files matched: {len(expected)}")


def check_each(name: str, paths: list[Path], find_problem: Callable[[Path], str | None]) -> Check:
    if not paths:
        # Zero files checked must not count as a pass.
        return Check(name, False, "found no file to check")
    problems = [f"{path.name}: {problem}" for path in paths if (problem := find_problem(path))]
    return Check(name, not problems, "; ".join(problems) or f"files checked: {len(paths)}")


def database_problem(path: Path) -> str | None:
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as db:
            # quick_check would be faster, but it does not compare indexes with their tables.
            result = db.execute("PRAGMA integrity_check(1)").fetchone()[0]
            if result != "ok":
                return f"integrity_check: {result.splitlines()[-1]}"
            tables = db.execute(
                "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT GLOB 'sqlite_*'"
            ).fetchall()
            if not tables:
                return "has no tables"
            for (table,) in tables:
                # A table name cannot be a "?" parameter, so quote it by hand.
                quoted = table.replace('"', '""')
                if db.execute(f'SELECT 1 FROM "{quoted}" LIMIT 1').fetchone() is None:
                    return f"table {table} is empty"
    except sqlite3.Error as error:
        return str(error)
    return None


def json_lines_problem(path: Path) -> str | None:
    number = 0
    with path.open("rb") as file:
        for number, line in enumerate(file, start=1):
            try:
                json.loads(line, parse_constant=refuse_constant)
            except (ValueError, RecursionError):  # RecursionError: nested too deeply
                # The error text is left out: it could quote restored data.
                return f"line {number} is not valid JSON"
    return None if number else "is empty"


def refuse_constant(name: str) -> None:
    """Python reads NaN and Infinity as numbers, but they are not valid JSON."""
    raise ValueError(name)
