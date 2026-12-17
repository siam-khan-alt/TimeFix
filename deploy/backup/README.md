# Database backup and restore

TimeFix treats the database as the business record. Back up daily, keep at
least one copy off the database host, encrypt it, and **test a restore before
real financial data is entered**. Canonical policy: [`docs/DEPLOYMENT.md`](../../docs/DEPLOYMENT.md)
§7 and [`docs/SECURITY.md`](../../docs/SECURITY.md).

## Backup

`backup.sh` writes a compressed custom-format dump and verifies it with
`pg_restore --list`. It needs the standard PostgreSQL client tools
(`pg_dump`, `pg_restore`) on `PATH`.

```bash
export DATABASE_URL='postgres://timefix:...@db-host:5432/timefix'
./deploy/backup/backup.sh --dir /var/backups/timefix --keep-days 14
```

What it does:

1. `pg_dump --format=custom` into `timefix-YYYYMMDDTHHMMSSZ.dump`.
2. Re-lists the archive to prove it is readable.
3. If `PRIVATE_MEDIA_ROOT` (default `./private_media`) contains files, writes and
   verifies `timefix-media-YYYYMMDDTHHMMSSZ.tar.gz` with the private job
   attachments.
4. Deletes local dumps and media archives older than the retention window.

Schedule it once per day from cron or the host scheduler, for example:

```cron
15 2 * * * cd /srv/timefix && DATABASE_URL="$(...)"; export DATABASE_URL; ./deploy/backup/backup.sh --dir /var/backups/timefix >> /var/log/timefix-backup.log 2>&1
```

Then copy the newest dump off-site (object storage, encrypted volume, or the
backup provider's own encrypted storage). Keep the encryption key/passphrase
separately from the dump.

## Restore

Always restore into a **new, empty database** first and smoke-test it.

```bash
createdb -h db-host -U timefix timefix_restore
TARGET_DATABASE_URL='postgres://timefix:...@db-host:5432/timefix_restore' \
  ./deploy/backup/restore.sh /var/backups/timefix/timefix-20260101T020000Z.dump
```

`--clean` drops existing objects in the target and is only for deliberate,
owner-approved restores. After restoring:

1. `python manage.py migrate --check` (schema matches the code).
2. Log in as the owner and spot-check customers, today's jobs, and an audit entry.
3. Record the restore time, archive used, and verification result.

If the backup includes a media archive (`timefix-media-*.tar.gz`), extract it
into an **empty** target `PRIVATE_MEDIA_ROOT` after restoring the database:

```bash
mkdir -p /srv/timefix/private_media
tar -xzf /var/backups/timefix/timefix-media-20260101T020000Z.tar.gz \
  -C /srv/timefix/private_media
```

Then open a job with an attachment to confirm the file downloads.

## Quarterly drill

Before Phase 4 (invoicing/payments) and then every quarter:

- Restore the latest dump into a scratch database.
- Confirm row counts for `customers`, `jobs`, and `core_auditlog`.
- Confirm the app boots against the scratch database.
- Delete the scratch database afterwards.

**Drill log:**

- 2026-12-11 — `backup.sh` + `restore.sh` against PostgreSQL 18 on a scratch
  database. Source and restored row counts matched for `core_user`,
  `customers_customer`, `jobs_job`, `finance_invoice`, `finance_payment`,
  `finance_expense`, `followups_followup` and `equipment_equipment`; the restored
  `JOB-2026-0001` and `INV-2026-0001` values matched. 38 migrations restored.
  The scratch database was dropped afterwards.

A backup that has never been restored is not a backup. Treat a failed nightly
job as an incident (`docs/DEPLOYMENT.md` §7).

## What is not backed up

`.env` secrets and provider-side configuration must be handled separately. Never
store secrets inside the dump directory. Private job attachments are included
when they exist under `PRIVATE_MEDIA_ROOT`; copy this root (and the database
dump) off-site on the same schedule.
