"""Unit tests: the checks on a plain directory, without restic."""

import json
import os
import shutil
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta

import pytest

from restore_drill.checks import (
    check_each,
    check_manifest,
    check_restored_files,
    database_problem,
    json_lines_problem,
    list_files,
)
from restore_drill.sample import write_manifest, write_sample

MAX_AGE_HOURS = 26


def make_database(path, *statements):
    with closing(sqlite3.connect(path)) as db, db:
        for statement in statements:
            db.execute(statement)
    return path


def problems(root):
    """Run every check and return the failed ones."""
    checks = check_restored_files(root, MAX_AGE_HOURS)
    assert [check.name for check in checks] == ["manifest", "databases", "json_lines"]
    return {check.name: check.detail for check in checks if not check.ok}


def manifest_check(root):
    return check_manifest(list_files(root), MAX_AGE_HOURS)


def test_sample_passes_every_check(tmp_path):
    write_sample(tmp_path)
    assert problems(tmp_path) == {}


def test_sample_can_be_written_twice(tmp_path):
    write_sample(tmp_path)
    write_sample(tmp_path)
    assert problems(tmp_path) == {}


def test_empty_directory_fails_every_check(tmp_path):
    assert len(problems(tmp_path)) == 3


def test_link_to_the_live_data_fails(tmp_path):
    """The link leads to good files, but the backup does not contain them."""
    write_sample(tmp_path / "live")
    shutil.copytree(tmp_path / "live", tmp_path / "restored")
    (tmp_path / "restored" / "shop.db").unlink()
    (tmp_path / "restored" / "shop.db").symlink_to(tmp_path / "live" / "shop.db")
    assert problems(tmp_path / "restored") == {
        "manifest": "shop.db: not a regular file",
        "databases": "found no file to check",
    }


def test_link_to_a_live_folder_fails(tmp_path):
    write_sample(tmp_path / "live")
    write_sample(tmp_path / "restored" / "data")
    write_manifest(tmp_path / "restored")
    shutil.rmtree(tmp_path / "restored" / "data")
    (tmp_path / "restored" / "data").symlink_to(tmp_path / "live")
    assert "data/shop.db: missing" in problems(tmp_path / "restored")["manifest"]


def test_manifest_with_absolute_paths_fails(tmp_path):
    write_sample(tmp_path / "live")
    shutil.copytree(tmp_path / "live", tmp_path / "restored")
    path = tmp_path / "restored" / "manifest.json"
    path.write_text(path.read_text().replace("shop.db", str(tmp_path / "live" / "shop.db")))
    assert f"{tmp_path}/live/shop.db: missing" in problems(tmp_path / "restored")["manifest"]


def test_link_that_leads_nowhere_fails(tmp_path):
    write_sample(tmp_path)
    (tmp_path / "events.jsonl").unlink()
    (tmp_path / "events.jsonl").symlink_to("nowhere")
    assert problems(tmp_path) == {
        "manifest": "events.jsonl: not a regular file",
        "json_lines": "found no file to check",
    }


def test_named_pipe_fails_instead_of_waiting_forever(tmp_path):
    write_sample(tmp_path)
    os.mkfifo(tmp_path / "pipe.jsonl")
    assert problems(tmp_path) == {"manifest": "pipe.jsonl: not in the manifest"}


def test_folder_that_is_named_like_a_file_is_fine(tmp_path):
    write_sample(tmp_path)
    (tmp_path / "old.jsonl").mkdir()
    assert problems(tmp_path) == {}


def test_read_only_folder_and_file_are_fine(tmp_path):
    folder = tmp_path / "data"
    write_sample(folder)
    make_database(folder / "shop.db", "PRAGMA journal_mode = WAL")
    write_manifest(folder)
    (folder / "events.jsonl").chmod(0o000)
    folder.chmod(0o500)
    assert problems(tmp_path) == {}


@pytest.mark.parametrize(
    ("content", "detail"),
    [
        ("not json", "manifest.json is not a valid manifest"),
        ("[]", "manifest.json is not a valid manifest"),
        ("[" * 200_000, "manifest.json is not a valid manifest"),
        ('{"files": {"a": {"size": 1, "sha256": ""}}}', "manifest.json is not a valid manifest"),
        # A time without a zone cannot be compared.
        (
            '{"created": "2026-01-01T00:00:00", "files": {}}',
            "manifest.json is not a valid manifest",
        ),
        (
            '{"created": "2026-01-01T00:00:00Z", "files": {"a": {}}}',
            "manifest.json is not a valid manifest",
        ),
        ('{"created": "2026-01-01T00:00:00Z", "files": {}}', "manifest.json lists no files"),
    ],
)
def test_unusable_manifest_fails(tmp_path, content, detail):
    (tmp_path / "manifest.json").write_text(content)
    check = manifest_check(tmp_path)
    assert (check.ok, check.detail) == (False, detail)


@pytest.mark.parametrize(
    ("age", "detail"),
    [
        (timedelta(days=100), "manifest.json: 2400.0 hours old, limit 26"),
        (timedelta(hours=-1), "manifest.json: dated in the future"),
    ],
)
def test_manifest_with_a_wrong_age_fails(tmp_path, age, detail):
    """The snapshot can be new while the job that writes the data stopped long ago."""
    write_sample(tmp_path)
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["created"] = (datetime.now(UTC) - age).isoformat()
    path.write_text(json.dumps(manifest))
    assert problems(tmp_path) == {"manifest": detail}


def test_file_that_is_not_in_the_manifest_fails(tmp_path):
    write_sample(tmp_path / "data")
    (tmp_path / "data" / "invoices.csv").touch()
    (tmp_path / "other.txt").touch()
    assert problems(tmp_path) == {
        "manifest": "../other.txt: not in the manifest; invoices.csv: not in the manifest"
    }


def test_manifest_finds_a_change_that_keeps_the_size(tmp_path):
    write_sample(tmp_path)
    events = tmp_path / "events.jsonl"
    events.write_text(events.read_text().replace('"order_id": 1}', '"order_id": 9}'))
    assert problems(tmp_path) == {"manifest": "events.jsonl: sha256 differs"}


def test_second_manifest_fails(tmp_path):
    write_sample(tmp_path / "a")
    write_sample(tmp_path / "b")
    assert manifest_check(tmp_path).detail == "expected one manifest.json, found 2"


def test_other_file_named_manifest_is_data(tmp_path):
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "manifest.json").write_text('{"name": "Shop"}')
    write_sample(tmp_path)
    assert manifest_check(tmp_path).detail == "files matched: 3"


def test_database_is_found_without_the_db_suffix(tmp_path):
    write_sample(tmp_path)
    content = (tmp_path / "shop.db").read_bytes()
    (tmp_path / "customers.sqlite").write_bytes(content[:8192])
    write_manifest(tmp_path)
    assert problems(tmp_path) == {"databases": "customers.sqlite: database disk image is malformed"}


def test_one_bad_file_among_good_ones_fails(tmp_path):
    paths = [tmp_path / "a.jsonl", tmp_path / "b.jsonl"]
    paths[0].write_text("{}\n")
    paths[1].write_text("oops\n")
    check = check_each("json_lines", paths, json_lines_problem)
    assert (check.ok, check.detail) == (False, "b.jsonl: line 1 is not valid JSON")


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b'{"a": 1}\n{"b": 2}\n', None),
        (b'{"a": 1}\n{"b": \n', "line 2 is not valid JSON"),
        (b'{"a": "\xff"}\n', "line 1 is not valid JSON"),
        (b'{"a": NaN}\n', "line 1 is not valid JSON"),
        (b"{}\n-Infinity\n", "line 2 is not valid JSON"),
        (b"{}\n\n", "line 2 is not valid JSON"),
        (b"[" * 200_000, "line 1 is not valid JSON"),
        (b"", "is empty"),
    ],
)
def test_json_lines(tmp_path, content, problem):
    path = tmp_path / "events.jsonl"
    path.write_bytes(content)
    assert json_lines_problem(path) == problem


def test_database_that_is_not_sqlite_fails(tmp_path):
    path = tmp_path / "shop.db"
    path.write_bytes(b"x" * 4096)
    assert database_problem(path) == "file is not a database"


def test_database_without_tables_fails(tmp_path):
    path = tmp_path / "shop.db"
    path.touch()
    assert database_problem(path) == "has no tables"


def test_table_with_a_quote_in_its_name(tmp_path):
    path = make_database(tmp_path / "shop.db", 'CREATE TABLE "a""b" (id INTEGER)')
    assert database_problem(path) == 'table a"b is empty'
    make_database(path, 'INSERT INTO "a""b" VALUES (1)')
    assert database_problem(path) is None


def test_index_that_does_not_match_its_table_fails(tmp_path):
    path = make_database(
        tmp_path / "shop.db",
        "CREATE TABLE orders (id INTEGER, product_id INTEGER)",
        "INSERT INTO orders VALUES (1, 7)",
        "CREATE INDEX by_product ON orders (id)",
        # Now claim that the index holds the other column.
        "PRAGMA writable_schema = ON",
        "UPDATE sqlite_schema SET sql = replace(sql, '(id)', '(product_id)') WHERE type = 'index'",
    )
    assert database_problem(path) == "integrity_check: row 1 missing from index by_product"


def test_database_whose_tables_are_only_in_the_missing_log_fails(tmp_path):
    """SQLite keeps new writes in shop.db-wal first. Here that is still everything.

    If older data were already in shop.db, no check could notice the missing rows.
    """
    (tmp_path / "restored").mkdir()
    with closing(sqlite3.connect(tmp_path / "shop.db")) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.execute("CREATE TABLE orders (id INTEGER)")
        db.execute("INSERT INTO orders VALUES (1)")
        db.commit()
        shutil.copy(tmp_path / "shop.db", tmp_path / "restored")
    assert database_problem(tmp_path / "restored" / "shop.db") == "has no tables"


def test_manifest_format(tmp_path):
    write_sample(tmp_path)
    files = json.loads((tmp_path / "manifest.json").read_text())["files"]
    assert sorted(files) == ["events.jsonl", "shop.db"]
    assert files["shop.db"]["size"] == (tmp_path / "shop.db").stat().st_size
