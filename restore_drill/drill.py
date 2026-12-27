"""Run restic, collect the checks and build the report."""

import json
import os
import subprocess
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from restore_drill.checks import Check, check_age, check_restored_files

# https://restic.readthedocs.io/en/stable/075_scripting.html#exit-codes
RESTIC_ERRORS = {10: "the repository does not exist", 12: "wrong password"}
SECRETS = ("RESTIC_PASSWORD", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN")


class DrillError(Exception):
    """The drill could not run: bad configuration or a tool error, not a bad backup."""


def run_drill(max_age_hours: float) -> dict:
    report = {
        "started": datetime.now(UTC).isoformat(timespec="seconds"),
        "finished": None,
        "snapshot": None,
        "checks": [],
        "ok": False,
        "error": None,
    }
    try:
        require_settings()
        snapshot = latest_snapshot()
        if snapshot:
            report["snapshot"] = {
                key: snapshot.get(key) for key in ("id", "time", "hostname", "paths")
            }
        checks = run_checks(snapshot, max_age_hours)
        report["checks"] = [asdict(check) for check in checks]
        report["ok"] = all(check.ok for check in checks)
    except (DrillError, OSError) as error:
        report["error"] = str(error)
    report["finished"] = datetime.now(UTC).isoformat(timespec="seconds")
    return report


def require_settings() -> None:
    if not os.environ.get("RESTIC_REPOSITORY"):
        raise DrillError("RESTIC_REPOSITORY is not set")
    if not (os.environ.get("RESTIC_PASSWORD") or os.environ.get("RESTIC_PASSWORD_FILE")):
        raise DrillError("RESTIC_PASSWORD or RESTIC_PASSWORD_FILE is not set")


def run_checks(snapshot: dict | None, max_age_hours: float) -> list[Check]:
    checks = [check_snapshot(snapshot, max_age_hours)]
    if snapshot is None:
        return checks
    # A stale snapshot is still restored: the report then says if it is at least usable.
    with tempfile.TemporaryDirectory(prefix="restore-drill-") as target:
        restore = check_restore(snapshot["id"], target)
        checks.append(restore)
        if restore.ok:
            checks += check_restored_files(Path(target), max_age_hours)
    return checks


def latest_snapshot() -> dict | None:
    result = restic("snapshots", "--json")
    if result.returncode != 0:
        raise DrillError(f"restic snapshots failed: {error_text(result)}")
    return max(json.loads(result.stdout), key=snapshot_time, default=None)


def snapshot_time(snapshot: dict) -> datetime:
    return datetime.fromisoformat(snapshot["time"])


def check_snapshot(snapshot: dict | None, max_age_hours: float) -> Check:
    if snapshot is None:
        return Check("snapshot", False, "the repository has no snapshots")
    return check_age("snapshot", snapshot_time(snapshot), max_age_hours)


def check_restore(snapshot_id: str, target: str) -> Check:
    result = restic("restore", snapshot_id, "--target", target)
    if result.returncode != 0:
        return Check("restore", False, f"restic restore failed: {error_text(result)}")
    return Check("restore", True, "restic restore exited 0")


def restic(*args: str) -> subprocess.CompletedProcess[str]:
    # --no-lock: a lock is a write, and the drill role may only read.
    # --no-cache: a local cache could hide a file that is missing from the repository.
    command = ["restic", *args, "--no-lock", "--no-cache"]
    try:
        return subprocess.run(
            command, stdin=subprocess.DEVNULL, capture_output=True, text=True, check=False
        )
    except FileNotFoundError:
        raise DrillError("the restic program was not found") from None


def error_text(result: subprocess.CompletedProcess[str]) -> str:
    text = RESTIC_ERRORS.get(result.returncode) or result.stderr.strip()
    for name in SECRETS:
        if value := os.environ.get(name):
            text = text.replace(value, "***")
    return text[:500]
