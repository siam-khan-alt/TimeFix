#!/usr/bin/env bash
# Create a compressed PostgreSQL backup for TimeFix.
#
# Usage:
#   ./deploy/backup/backup.sh [--dir /var/backups/timefix] [--keep-days 14]
#
# Environment:
#   DATABASE_URL  - required, standard postgres:// URL (same as the app)
#   BACKUP_DIR    - optional, defaults to ./backups (see --dir)
#   BACKUP_KEEP_DAYS - optional, defaults to 14 (see --keep-days)
#   PRIVATE_MEDIA_ROOT - optional, defaults to ./private_media (job attachments)
#
# The dump uses the custom format (pg_dump -Fc), which supports selective
# restore with pg_restore and is compressed by default. Keep at least one copy
# off the database host; see deploy/backup/README.md.
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
MEDIA_DIR="${PRIVATE_MEDIA_ROOT:-./private_media}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dir) BACKUP_DIR="$2"; shift 2 ;;
    --keep-days) KEEP_DAYS="$2"; shift 2 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; exit 2 ;;
  esac
done

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo "DATABASE_URL is not set" >&2
  exit 1
fi

for tool in pg_dump pg_restore; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "Required tool '$tool' not found on PATH" >&2
    exit 1
  fi
done

mkdir -p "$BACKUP_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET="$BACKUP_DIR/timefix-$STAMP.dump"

echo "Writing $TARGET"
pg_dump --dbname="$DATABASE_URL" --format=custom --no-owner --no-privileges --file="$TARGET"

# Prove the archive is readable before rotating older files.
pg_restore --list "$TARGET" >/dev/null
echo "Verified archive: $TARGET"

if [[ -d "$MEDIA_DIR" ]] && [[ -n "$(ls -A "$MEDIA_DIR" 2>/dev/null)" ]]; then
  MEDIA_TARGET="$BACKUP_DIR/timefix-media-$STAMP.tar.gz"
  echo "Writing $MEDIA_TARGET"
  tar -C "$MEDIA_DIR" -czf "$MEDIA_TARGET" .
  tar -tzf "$MEDIA_TARGET" >/dev/null
  echo "Verified media archive: $MEDIA_TARGET"
else
  echo "No private media files found at $MEDIA_DIR (skipping media archive)."
fi

# Keep a simple rolling window. Remote/off-site copies are the operator's job.
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'timefix-*.dump' -o -name 'timefix-media-*.tar.gz' \) -mtime "+$KEEP_DAYS" -print -delete

echo "Done. Backups in $BACKUP_DIR (keeping ${KEEP_DAYS} days)."
