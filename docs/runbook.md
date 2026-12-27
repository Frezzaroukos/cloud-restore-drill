# Runbook

## The alarm fired

Open the latest run of the `drill` workflow on GitHub and find the case below.

**There is no run in the last day.** GitHub dropped it or turned the schedule off. After 60
days without activity it does that to every schedule in the repository, so the backup has
probably stopped too.

```
gh workflow enable backup.yml
gh workflow enable drill.yml
gh workflow run backup.yml    # wait until this run has passed
gh workflow run drill.yml
```

**The run stopped before the step "Restore the latest snapshot and check it".** The backup
may be fine. Look at the build, or at the AWS login. A refused login usually means that
the repository, the branch, the name of the workflow or the role changed; compare them with
`infra/iam.tf`.

**The drill step failed.** Read the report in its log.

| Failed check | Meaning | First step |
| --- | --- | --- |
| `snapshot` | There is no recent backup. | Look at the `backup` workflow. |
| `snapshot`: dated in the future | The clock of the backup machine was wrong. Every drill fails until that date. | Correct the clock. Then remove that snapshot with `restic forget SNAPSHOT_ID` and your own login. The writer role cannot delete it. |
| `restore` | restic could not restore everything. | Read `detail`. A full disk or a lost connection also ends here, so run the drill once more. Then run `restic check --read-data --no-lock` with your own login. |
| `manifest` | A file is missing, not listed, or different from what was written before the backup. | Compare the file with the live one. |
| `manifest`: hours old | The backup runs, but the data in it is old. | Look at the job that exports the data. |
| `databases` | A database is broken or has an empty table. | Check the live database now. It may be broken too. |
| `json_lines` | A line in a `.jsonl` file is not valid JSON. | Check the live file at that line. |

If the report has an `error` instead, the drill could not run. The text names the cause.

After the fix, run `gh workflow run drill.yml` and check that it passes. The alarm stays on
until the failed result is 30 hours old. Until then a new failure sends no new email,
because CloudWatch only sends one when the state changes. Watch the workflow runs.

## Restore for real

The two AWS roles only trust GitHub, so use your own AWS login with read access to the
bucket. Always restore into a new folder, never over live data.

```
eval "$(aws configure export-credentials --format env)"
export RESTIC_REPOSITORY=s3:s3.REGION.amazonaws.com/BUCKET
export RESTIC_PASSWORD_FILE=/path/to/password-file
restic snapshots --no-lock
restic restore SNAPSHOT_ID --target NEW_FOLDER --no-lock
```

`--no-lock` is there because a lock is a write, and read access is enough for a restore.

If the latest snapshot is bad, take the newest one from before the problem started.

## First setup

1. Create the GitHub repository first. The roles trust its numeric ID:

   ```
   gh api repos/OWNER/NAME --jq '"\(.owner.login)@\(.owner.id)/\(.name)@\(.id)"'
   ```

2. Write `infra/terraform.tfvars`. Git ignores it.

   ```
   bucket_name       = "..."
   github_repository = "..."   # the output of step 1
   alert_email       = "..."
   ```

3. Run `tofu init` and `tofu apply` in `infra/`. If the account already has a GitHub OIDC
   provider, import it first; the command is in `infra/iam.tf`. Then check that the plan
   does not remove an audience that another project needs. The state is a local file.
   Move it to a remote backend before a second person works on this.

4. Open the confirmation link that AWS sends to the email address. Without it, no alarm
   message arrives.

5. Still in `infra/`, give GitHub the settings. Keep a copy of the restic password in a
   password manager: without it nobody can read the backups.

   ```
   gh variable set AWS_REGION --body eu-central-1
   gh variable set BACKUP_BUCKET --body "$(tofu output -raw bucket)"
   gh variable set BACKUP_ROLE_ARN --body "$(tofu output -raw backup_writer_role_arn)"
   gh variable set DRILL_ROLE_ARN --body "$(tofu output -raw drill_reader_role_arn)"
   gh secret set RESTIC_PASSWORD
   ```

6. Create the repository with the first backup. When that run is green, run the drill.

   ```
   gh workflow run backup.yml -f init=true
   gh workflow run drill.yml
   ```

The alarm fires after step 3, because no drill has reported yet. It clears after the first
good drill.

## Other tasks

- **Test the alarm.** Turn the drill off with `gh workflow disable drill.yml`. By the AWS
  documentation, the alarm fires about 30 to 31 hours after the last good run. Nobody has
  watched this happen yet. Then turn the drill on again.
- **Undo a delete or overwrite in the bucket.** The bucket keeps old versions for 30 days
  (`old_version_days`). List them with `aws s3api list-object-versions`.
- **Remove old snapshots.** The writer role cannot delete backups, so the repository only
  grows. Use your own login, and leave out `--dry-run` when the list looks right:
  `restic forget --keep-daily 7 --keep-weekly 4 --prune --dry-run`.
- **Change the drill schedule.** Set `alarm_window_hours` to the new interval plus some
  slack. The maximum is 168.
- **Remove everything.** `tofu destroy` is refused, so nobody deletes the backups by
  accident. If you are sure:
  1. Empty the bucket by hand, including the old versions.
  2. If you imported the GitHub OIDC provider, run
     `tofu state rm aws_iam_openid_connect_provider.github`. Without this, the destroy
     breaks the AWS login of every other repository that uses it.
  3. Run `tofu destroy -var protect_bucket=false`.
