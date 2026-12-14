#!/bin/bash
# Daily 同频 Campus backup. Runs on the VM as root from samewave-backup.timer (or by hand).
#   backup.sh            dump the database and pack the photos, keep 7 days here, upload to Azure Blob
#   backup.sh restore-test [blob-folder]
#                        download a backup from Blob (default: the newest) and restore it into a
#                        scratch database and folder, check it, then delete them. Live data is untouched.
# Azure sign-in uses the VM's managed identity; there is no storage key. The token is kept in a
# root-only temporary file and never printed or put on a command line.
# The env file (keys and passwords) is deliberately NOT backed up here: the owner keeps a private
# copy elsewhere, because a backup and the key that decrypts it must not sit in the same place.
set -euo pipefail
export LC_ALL=C.UTF-8

# Your Azure storage account name, from /etc/samewave/backup.env (SAMEWAVE_BACKUP_ACCOUNT=...).
# shellcheck source=/dev/null
[ -f /etc/samewave/backup.env ] && . /etc/samewave/backup.env
ACCOUNT="${SAMEWAVE_BACKUP_ACCOUNT:?Set SAMEWAVE_BACKUP_ACCOUNT in /etc/samewave/backup.env}"
CONTAINER=backups
BLOB_URL="https://$ACCOUNT.blob.core.windows.net/$CONTAINER"
API_VERSION=2023-11-03
LOCAL=/var/backups/samewave
PHOTOS_PARENT=/srv/samewave/shared/runtime
PHOTOS_DIR=django-campus
DB=samewave
KEEP_LOCAL_DAYS=7

[ "$(id -u)" -eq 0 ] || { echo "Run as root (sudo)."; exit 1; }
umask 077
install -d -o root -g root -m 700 "$LOCAL"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

auth_header() {  # (tracing is switched off here so `bash -x` cannot show the token) write "Authorization: Bearer ..." to a 600 file, from the VM's managed identity
  local token
  { set +x; } 2>/dev/null
  token="$(curl -fsS -H Metadata:true --max-time 10 \
    'http://169.254.169.254/metadata/identity/oauth2/token?api-version=2018-02-01&resource=https%3A%2F%2Fstorage.azure.com%2F' |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["access_token"])')"
  printf 'Authorization: Bearer %s\n' "$token" > "$WORK/auth"
}

upload() {  # upload <file> <blob name>
  local code
  code="$(curl -sS -o "$WORK/upload.out" -w '%{http_code}' --max-time 600 -X PUT -H @"$WORK/auth" \
    -H "x-ms-version: $API_VERSION" -H 'x-ms-blob-type: BlockBlob' -H 'Content-Type: application/octet-stream' \
    --data-binary @"$1" "$BLOB_URL/$2")"
  [ "$code" = 201 ] || { echo "Upload of $2 failed (HTTP $code)."; exit 1; }
  echo "  uploaded $2 ($(stat -c %s "$1") bytes)"
}

download() {  # download <blob name> <file>
  local code
  code="$(curl -sS -o "$2" -w '%{http_code}' --max-time 600 -H @"$WORK/auth" -H "x-ms-version: $API_VERSION" "$BLOB_URL/$1")"
  [ "$code" = 200 ] || { echo "Download of $1 failed (HTTP $code)."; exit 1; }
}

newest_folder() {  # newest backup folder name in Blob, e.g. 20261120-193000
  curl -fsS --max-time 60 -H @"$WORK/auth" -H "x-ms-version: $API_VERSION" \
    "$BLOB_URL?restype=container&comp=list&prefix=&delimiter=/" |
    grep -o '<BlobPrefix><Name>[0-9]\{8\}-[0-9]\{6\}/</Name>' | sed 's#.*<Name>\(.*\)/</Name>#\1#' | sort | tail -n 1 || true
}

backup() {
  local stamp; stamp="$(date -u +%Y%m%d-%H%M%S)"
  echo "== Backup $stamp =="
  # Intended: pg_dump runs as postgres, but root (this script) writes the file, because the backup
  # folder is root-only (700) and the postgres user must not be able to write or read it.
  # shellcheck disable=SC2024
  sudo -u postgres pg_dump -Fc "$DB" > "$LOCAL/$stamp-db.dump"
  tar -C "$PHOTOS_PARENT" --exclude="$PHOTOS_DIR/square-video-incoming" -czf "$LOCAL/$stamp-photos.tar.gz" "$PHOTOS_DIR"
  (cd "$LOCAL" && sha256sum "$stamp-db.dump" "$stamp-photos.tar.gz" > "$stamp-SHA256SUMS")
  chmod 600 "$LOCAL/$stamp"-*
  auth_header
  for part in db.dump photos.tar.gz SHA256SUMS; do upload "$LOCAL/$stamp-$part" "$stamp/$part"; done
  find "$LOCAL" -maxdepth 1 -type f -regex '.*/[0-9]\{8\}-[0-9]\{6\}-.*' -mtime +"$KEEP_LOCAL_DAYS" -delete
  echo "Backup $stamp done. Blob keeps 30 days (lifecycle rule); this server keeps $KEEP_LOCAL_DAYS days."
}

restore_test() {
  local folder="${1:-}" scratch=samewave_restore_test tables rows
  auth_header
  [ -n "$folder" ] || folder="$(newest_folder)"
  [[ "$folder" =~ ^[0-9]{8}-[0-9]{6}$ ]] || { echo "No backup folder found in Blob."; exit 1; }
  echo "== Restore test of $folder from Blob =="
  for part in db.dump photos.tar.gz SHA256SUMS; do download "$folder/$part" "$WORK/$folder-$part"; done
  (cd "$WORK" && sha256sum -c "$folder-SHA256SUMS" --quiet) && echo "  checksums match"
  chmod 700 "$WORK"
  chmod 600 "$WORK/$folder-db.dump"
  sudo -u postgres dropdb --if-exists "$scratch"
  sudo -u postgres createdb "$scratch"
  # Intended: root opens the root-only (600) dump file as stdin so the postgres user never needs
  # directory or file read permissions on $WORK or the dump file.
  # shellcheck disable=SC2024
  sudo -u postgres pg_restore --no-owner --exit-on-error -Fc -d "$scratch" < "$WORK/$folder-db.dump"
  tables="$(sudo -u postgres psql -d "$scratch" -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='public'")"
  rows="$(sudo -u postgres psql -d "$scratch" -tAc "SELECT count(*) FROM django_migrations")"
  echo "  restored database: $tables tables, $rows applied migrations"
  sudo -u postgres dropdb "$scratch"
  mkdir "$WORK/photos" && tar -C "$WORK/photos" -xzf "$WORK/$folder-photos.tar.gz"
  echo "  restored photos folder: $(find "$WORK/photos/$PHOTOS_DIR" -type f | wc -l) files"
  [ "$tables" -gt 0 ] && [ "$rows" -gt 0 ] || { echo "Restore test FAILED."; exit 1; }
  echo "Restore test passed; the scratch database and folder were deleted. Live data was not touched."
}

case "${1:-backup}" in
  backup) backup ;;
  restore-test) restore_test "${2:-}" ;;
  *) echo "Usage: backup.sh [backup | restore-test [folder]]"; exit 1 ;;
esac
