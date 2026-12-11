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
3. Deletes local dumps older than the retention window.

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

Uploaded files/media (not used in Phase 1/2) and `.env` secrets must be
handled separately. Never store secrets inside the dump directory.
