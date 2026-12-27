"""Integration tests: the real restic program with a repository in a local directory."""

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing
from datetime import datetime, timedelta

import pytest

from restore_drill.__main__ import main
from restore_drill.sample import write_manifest, write_sample

PASSWORD = "test-password-123"


def restic(*args):
    subprocess.run(["restic", "--quiet", *args], check=True, capture_output=True)


@pytest.fixture
def data(tmp_path):
    write_sample(tmp_path / "data")
    return tmp_path / "data"


@pytest.fixture(scope="session")
def empty_repo(tmp_path_factory):
    """One repository, copied for each test, because "restic init" takes seconds."""
    folder = tmp_path_factory.mktemp("restic")
    env = {
        "PATH": os.environ["PATH"],
        "RESTIC_REPOSITORY": str(folder / "repo"),
        "RESTIC_PASSWORD": PASSWORD,
        "RESTIC_CACHE_DIR": str(folder / "cache"),
    }
    subprocess.run(["restic", "init"], env=env, check=True, capture_output=True)
    return folder / "repo"


@pytest.fixture
def repo(empty_repo, tmp_path, monkeypatch):
    path = shutil.copytree(empty_repo, tmp_path / "repo")
    monkeypatch.setenv("RESTIC_REPOSITORY", str(path))
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    monkeypatch.setenv("RESTIC_CACHE_DIR", str(tmp_path / "cache"))
    return path


@pytest.fixture
def drill(capsys):
    """Run the drill and return the exit code and the report."""

    def run(*args):
        code = main(["run", *args])
        return code, json.loads(capsys.readouterr().out)

    return run


def failed(report):
    return {check["name"]: check["detail"] for check in report["checks"] if not check["ok"]}


def test_good_backup_passes(data, repo, drill, tmp_path, monkeypatch):
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    restic("backup", "--host", "shop", str(data))

    code, report = drill("--report", str(tmp_path / "report.json"))

    assert code == 0
    assert report["ok"] is True
    assert report["error"] is None
    assert len(report["snapshot"]["id"]) == 64
    assert (report["snapshot"]["hostname"], report["snapshot"]["paths"]) == ("shop", [str(data)])
    assert [check["name"] for check in report["checks"]] == [
        "snapshot",
        "restore",
        "manifest",
        "databases",
        "json_lines",
    ]
    assert json.loads((tmp_path / "report.json").read_text()) == report
    assert list(work.iterdir()) == []  # the restored data is deleted afterwards


def corrupt_database(data):
    path = data / "shop.db"
    content = bytearray(path.read_bytes())
    # Damage only the last page. Reading the first rows of each table still works.
    content[-4096:] = b"\xff" * 4096
    path.write_bytes(content)
    write_manifest(data)


def empty_table(data):
    with closing(sqlite3.connect(data / "shop.db")) as db, db:
        db.execute("DELETE FROM orders")
    write_manifest(data)


def break_json_line(data):
    lines = (data / "events.jsonl").read_text().splitlines()
    lines[2] = lines[2][:10]
    (data / "events.jsonl").write_text("\n".join(lines))
    write_manifest(data)


def change_file(data):
    with closing(sqlite3.connect(data / "shop.db")) as db, db:
        db.execute("UPDATE products SET price_cents = 1")


def remove_file(data):
    (data / "shop.db").rename(data / "renamed.db")


@pytest.mark.parametrize(
    ("damage", "check", "detail"),
    [
        # These three rewrite the manifest, so the hashes match and only the content is wrong.
        (corrupt_database, "databases", "shop.db: integrity_check: "),
        (empty_table, "databases", "shop.db: table orders is empty"),
        (break_json_line, "json_lines", "events.jsonl: line 3 is not valid JSON"),
        (change_file, "manifest", "shop.db: sha256 differs"),
        (remove_file, "manifest", "shop.db: missing"),
    ],
)
def test_damaged_data_fails_one_check(data, repo, drill, damage, check, detail):
    damage(data)
    restic("backup", str(data))
    code, report = drill()
    assert code == 1
    assert report["ok"] is False
    assert list(failed(report)) == [check]
    assert detail in failed(report)[check]


@pytest.mark.parametrize(
    ("time", "detail"),
    [
        ("2020-01-01 00:00:00", "hours old, limit 26"),
        (f"{datetime.now() + timedelta(hours=1):%Y-%m-%d %H:%M:%S}", "dated in the future"),
    ],
)
def test_snapshot_with_a_wrong_age_fails(data, repo, drill, time, detail):
    restic("backup", "--time", time, str(data))
    code, report = drill()
    assert code == 1
    assert list(failed(report)) == ["snapshot"]
    assert detail in failed(report)["snapshot"]


def test_max_age_can_be_raised(data, repo, drill):
    restic("backup", "--time", "2020-01-01 00:00:00", str(data))
    assert drill("--max-age-hours", "10000000")[0] == 0


def test_newest_snapshot_is_used(data, repo, drill):
    restic("backup", str(data))
    restic("backup", "--time", "2020-01-01 00:00:00", str(data))
    assert drill()[0] == 0


def test_empty_repository_fails(repo, drill):
    code, report = drill()
    assert code == 1
    assert failed(report) == {"snapshot": "the repository has no snapshots"}


def overwrite(files):
    for path in files:
        path.chmod(0o600)
        path.write_bytes(b"\0" * path.stat().st_size)


def test_damaged_repository_fails_the_restore(data, repo, drill):
    restic("backup", str(data))
    overwrite(repo.glob("data/*/*"))
    code, report = drill()
    assert code == 1
    assert list(failed(report)) == ["restore"]


def test_local_cache_does_not_hide_damage(data, repo, drill, tmp_path):
    """The backup leaves copies of some repository files in the cache. Damage only those."""
    restic("backup", str(data))
    cached = {path.name for path in tmp_path.glob("cache/*/data/*/*")}
    assert cached
    overwrite(path for path in repo.glob("data/*/*") if path.name in cached)
    code, report = drill()
    assert code == 1
    assert list(failed(report)) == ["restore"]


def test_drill_does_not_write_to_the_repository(data, repo, drill):
    restic("backup", str(data))
    folders = [repo, *(path for path in repo.rglob("*") if path.is_dir())]
    for folder in folders:
        folder.chmod(0o500)
    try:
        assert drill()[0] == 0
    finally:
        for folder in folders:
            folder.chmod(0o700)


def test_wrong_password_is_an_error(data, repo, drill, monkeypatch):
    restic("backup", str(data))
    monkeypatch.setenv("RESTIC_PASSWORD", "not-the-password")
    code, report = drill()
    assert code == 2
    assert report["ok"] is False
    assert report["error"] == "restic snapshots failed: wrong password"


def test_password_file_works(data, repo, drill, monkeypatch, tmp_path):
    restic("backup", str(data))
    (tmp_path / "password").write_text(PASSWORD)
    monkeypatch.delenv("RESTIC_PASSWORD")
    monkeypatch.setenv("RESTIC_PASSWORD_FILE", str(tmp_path / "password"))
    assert drill()[0] == 0


def test_missing_repository_is_an_error(drill, monkeypatch, tmp_path):
    monkeypatch.setenv("RESTIC_REPOSITORY", str(tmp_path / "nothing-here"))
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    code, report = drill()
    assert code == 2
    assert report["error"] == "restic snapshots failed: the repository does not exist"


@pytest.mark.parametrize(
    ("name", "error"),
    [
        ("RESTIC_REPOSITORY", "RESTIC_REPOSITORY is not set"),
        ("RESTIC_PASSWORD", "RESTIC_PASSWORD or RESTIC_PASSWORD_FILE is not set"),
    ],
)
def test_missing_setting_is_an_error(drill, monkeypatch, name, error):
    monkeypatch.setenv("RESTIC_REPOSITORY", "unused")
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    monkeypatch.setenv(name, "")  # GitHub Actions passes an unset secret as an empty string
    code, report = drill()
    assert (code, report["error"]) == (2, error)


def test_missing_restic_is_an_error(drill, monkeypatch, tmp_path):
    monkeypatch.setenv("RESTIC_REPOSITORY", "unused")
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    monkeypatch.setenv("PATH", str(tmp_path))
    code, report = drill()
    assert (code, report["error"]) == (2, "the restic program was not found")


def test_secrets_are_removed_from_the_report(drill, monkeypatch, tmp_path):
    fake = tmp_path / "restic"
    fake.write_text('#!/bin/sh\necho "$RESTIC_PASSWORD $AWS_SECRET_ACCESS_KEY" >&2\nexit 1\n')
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("RESTIC_REPOSITORY", "unused")
    monkeypatch.setenv("RESTIC_PASSWORD", PASSWORD)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "fake-aws-key")
    code, report = drill()
    assert (code, report["error"]) == (2, "restic snapshots failed: *** ***")


def test_no_place_to_restore_to_is_an_error(data, repo, drill, tmp_path, monkeypatch):
    restic("backup", str(data))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "missing"))
    code, report = drill()
    assert code == 2
    assert "No such file or directory" in report["error"]


def test_report_that_cannot_be_written_is_an_error(repo, drill, tmp_path):
    assert drill("--report", str(tmp_path / "missing" / "report.json"))[0] == 2


@pytest.mark.parametrize("hours", ["0", "-1", "nan", "inf", "soon"])
def test_bad_max_age_is_an_error(hours):
    with pytest.raises(SystemExit) as stop:
        main(["run", f"--max-age-hours={hours}"])
    assert stop.value.code == 2


def test_command_line_exit_codes(tmp_path):
    command = [sys.executable, "-m", "restore_drill"]
    sample = subprocess.run([*command, "sample", "--out", str(tmp_path / "data")], check=False)
    run = subprocess.run([*command, "run"], capture_output=True, check=False)
    assert (sample.returncode, run.returncode) == (0, 2)
