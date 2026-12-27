# cloud-restore-drill

[![ci](https://github.com/Frezzaroukos/cloud-restore-drill/actions/workflows/ci.yml/badge.svg)](https://github.com/Frezzaroukos/cloud-restore-drill/actions/workflows/ci.yml)

A backup nobody has restored is a guess. This project restores the latest
[restic](https://restic.net) backup from S3 every day, checks the data, and raises an
alarm in two cases: the check failed, or no good result arrived.

```
backup job                              drill job
    | writer role                           | reader role
    v                                       v
S3 bucket (encrypted, versioned) ---> restore into an empty folder, check the files
                                            |
                                            v
                          CloudWatch metric RestoreDrill/Success = 1 or 0
                                            |
                                            v
               alarm on a 0, or on 30 hours of silence ---> SNS topic ---> email
```

## Try it

You need Docker with Compose, and make. No AWS account. Each command starts a local S3
server, backs up fake shop data to it, runs the drill, and removes the server and its data.

```
make demo            # a good backup: the drill passes
make demo-damaged    # a backup of a broken database: the drill must fail
```

The second one shows the point. The backup finishes without an error and so does the
restore, but the data is not usable. Shortened output:

```
snapshot    ok      0.0 hours old, limit 26
restore     ok      restic restore exited 0
manifest    failed  shop.db: size is 8192, expected 24576
databases   failed  shop.db: database disk image is malformed
json_lines  ok      files checked: 1
```

## What the drill checks

1. **snapshot**: there is one, and it is not older than `--max-age-hours`.
2. **restore**: restic restores it without an error.
3. **manifest**: the backup holds exactly the files listed in `manifest.json`, with the same
   size and sha256. The manifest is not older than `--max-age-hours` either. This catches a
   new snapshot of old data.
4. **databases**: every SQLite file passes `PRAGMA integrity_check` and has no empty table.
5. **json_lines**: every line of every `.jsonl` file is valid JSON. A blank line is not.

The result is a JSON report. Exit code 0 means all checks passed, 1 means a check
failed, and 2 means the drill could not run, for example because of a wrong password.

A backup needs at least one SQLite file, at least one `.jsonl` file, and this
`manifest.json` in its top folder. File names are relative to that folder.
`write_manifest` in `restore_drill/sample.py` writes it.

```
{
  "created": "2026-12-27T02:17:00+00:00",
  "files": {
    "shop.db": { "size": 24576, "sha256": "..." }
  }
}
```

## How the alarm works

- The drill runs once a day and publishes 1 or 0.
- The alarm takes the lowest value of the last 30 hours, so one failed drill fires it.
- If nothing arrives for 30 hours, the gap counts as 0 and fires it too. This covers a
  deleted workflow, a broken login, or a run that GitHub dropped. GitHub also turns off
  schedules in public repositories after 60 days without activity.
- After a failure it stays on until that result is 30 hours old, even if a later run is
  good. [docs/runbook.md](docs/runbook.md) says what to do.

## Decisions

| Decision | Reason |
| --- | --- |
| Daily drill | A CloudWatch alarm can look back 7 days at most, so a monthly drill could not use it. |
| `restic --no-cache` | In a test, a warm local cache hid a damaged file in the repository. |
| `restic --no-lock` | A lock is a write, and the drill may not write to the bucket. |
| Two roles | The writer cannot delete backups. It can overwrite a file, but the bucket keeps the old copy for 30 days. The reader can only list and read the bucket, and publish the metric. |
| GitHub OIDC | No AWS keys are stored in GitHub. Each role trusts one workflow on one branch of one repository. |
| Python standard library | No runtime packages to update. restic does the hard part. |
| versitygw as the local S3 server | It is maintained and has a read-only mode, which stands in for the reader role. The MinIO and LocalStack repositories are archived (checked on 2026-12-27). |

## Folders

- `restore_drill/`: the program. `tests/`: its tests, run with the real restic program.
- `infra/`: OpenTofu code for the bucket, roles, alarm, topic and budget, with tests.
- `demo/`: the local S3 server and the two demo cases.
- `k8s/`: the drill as a Kubernetes CronJob. It does not publish the metric, and it needs
  its own AWS keys because the reader role only trusts GitHub.
- `.github/workflows/`: `ci` tests everything. `backup` and `drill` run daily and are
  skipped until their repository variables exist.

Run the tests with `make test` (needs uv and restic) and `make test-infra` (needs OpenTofu).

## Status

As of 2026-12-27:

- **It has not been applied to a real AWS account yet.** The infrastructure tests use a
  mocked provider. They check what the policies and the alarm say, not how AWS behaves.
- The Python tests, the infrastructure tests and both demo cases pass on my machine.
- The `ci` workflow passes on GitHub. It includes a good and a damaged restore from S3, and
  the Kubernetes job in a kind cluster.
- The `backup` and `drill` workflows have not run: they wait for an AWS account.

## Limits

- The checks prove that the files match the manifest and are readable. They do not start
  the shop application on the restored data.
- Rows that were lost before the manifest was written are not noticed. The job that exports
  the data should write the manifest, so that its time is the age of the data.
- One repository must hold one backup job. The drill takes the newest snapshot, so a second
  machine could hide that the first one stopped.
- A link is not followed, because it could lead to the live data. A backup with links fails.
- The backup is in one bucket in one AWS account. Losing the account loses the backup.
- SQLite is the only database it can check.

I build with AI coding agents and check the work with tests.

License: MIT
