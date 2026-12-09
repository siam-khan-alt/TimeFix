#!/usr/bin/env bash
# Restore a TimeFix PostgreSQL backup into an empty database.
#
# Usage:
#   TARGET_DATABASE_URL=postgres://user:pass@host:5432/restore_db \
#     ./deploy/backup/restore.sh /var/backups/timefix/timefix-20260101T020000Z.dump
#
# Safety:
#   - Refuses to run without TARGET_DATABASE_URL.
#   - Refuses to overwrite objects unless --clean is passed explicitly.
#   - Always restore into a fresh/verified database first, check the app, and
#     only then consider promoting it. Never point this at the live database
#     without a current backup and owner approval (docs/DEPLOYMENT.md §7).
set -euo pipefail

CLEAN=0
if [[ "${1:-}" == "--clean" ]]; then
  CLEAN=1
  shift
fi

ARCHIVE="${1:-}"
if [[ -z "$ARCHIVE" ]]; then
  sed -n '2,14p' "$0" >&2
  exit 2
fi
if [[ ! -f "$ARCHIVE" ]]; then
  echo "Backup not found: $ARCHIVE" >&2
  exit 1
fi
if [[ -z "${TARGET_DATABASE_URL:-}" ]]; then
  echo "TARGET_DATABASE_URL is not set" >&2
  exit 1
fi
if ! command -v pg_restore >/dev/null 2>&1; then
  echo "pg_restore not found on PATH" >&2
  exit 1
fi

echo "Verifying archive readability"
pg_restore --list "$ARCHIVE" >/dev/null

ARGS=(--dbname="$TARGET_DATABASE_URL" --no-owner --no-privileges --exit-on-error)
if [[ "$CLEAN" == "1" ]]; then
  echo "Restoring with --clean (existing objects will be dropped)"
  ARGS+=(--clean --if-exists)
fi

echo "Restoring $ARCHIVE"
pg_restore "${ARGS[@]}" "$ARCHIVE"

echo "Restore complete. Run 'python manage.py migrate --check' and smoke-test the app."
