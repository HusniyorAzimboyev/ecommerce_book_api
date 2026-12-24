#!/usr/bin/env bash
# Makes one encrypted backup of Book Journey and writes it to stdout.
#
# The PC runs this over SSH with a key that can do nothing else (a forced
# command in authorized_keys), so it takes no arguments. Only the encrypted
# file leaves the server, and the server holds only the public half of the key.
# The last lines on stderr describe the file so the PC can check what arrived.
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-$HOME/ecommerce_book_api}"
STATE_DIR="${STATE_DIR:-$HOME/.config/bookjourney-backup}"
WORK_BASE="${WORK_BASE:-/var/tmp}"
DOCKER="${DOCKER:-sudo docker}"
SERVER_FILES="${SERVER_FILES:-/etc/nginx/sites-available/api.azimboyev.uz /etc/nginx/sites-available/book.azimboyev.uz}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

die() { echo "backup failed: $*" >&2; exit 1; }
# stdin/stdout always go through pipes: a snap-installed Docker may not be
# allowed to write to files the shell opened for it.
compose() { $DOCKER compose "$@"; }
psql_live() { compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -qAt -v ON_ERROR_STOP=1'; }

[ -s "$STATE_DIR/public.asc" ] || die "no public key at $STATE_DIR/public.asc"
exec 9>"$STATE_DIR/lock"
flock -n 9 || die "another backup is already running"

work="$(mktemp -d "$WORK_BASE/bj-backup.XXXXXX")"
trap 'rm -rf "$work"' EXIT
data="$work/data"
mkdir -p "$data/config"
cd "$APP_DIR"

compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' </dev/null | cat >"$data/db.dump"
tables="$(cat "$data/db.dump" | compose exec -T db pg_restore --list | grep -c 'TABLE DATA' || true)"
[ "$tables" -gt 0 ] || die "the database dump lists no tables"

# Uploaded media and the private proof-of-rights files.
compose exec -T web tar -C /app -cf - media private </dev/null | cat >"$data/files.tar"

cat "$SCRIPT_DIR/counts.sql" | psql_live | cat >"$data/counts.txt"
echo "files $(tar -tf "$data/files.tar" | grep -vc '/$' || true)" >>"$data/counts.txt"

cp "$APP_DIR/.env" "$data/config/env"
for file in $SERVER_FILES; do
    cp "$file" "$data/config/$(basename "$file").nginx"
done
git -C "$APP_DIR" rev-parse HEAD >"$data/config/commit.txt"
cp "$APP_DIR/docs/RESTORE.md" "$data/RESTORE.md"

tar -C "$data" -cf - . | gpg --batch --no-tty --quiet --compress-algo none \
    --recipient-file "$STATE_DIR/public.asc" --encrypt --output "$work/backup.tar.gpg"

count() { awk -v name="$1" '$1 == name { print $2 }' "$data/counts.txt"; }
report="BOOKJOURNEY-BACKUP"
report+=" sha256=$(sha256sum <"$work/backup.tar.gpg" | cut -d' ' -f1)"
report+=" bytes=$(stat -c %s "$work/backup.tar.gpg")"
report+=" db_bytes=$(stat -c %s "$data/db.dump")"
report+=" files_bytes=$(stat -c %s "$data/files.tar")"
for name in books users library_entries reading_days; do
    report+=" $name=$(count "$name")"
done
echo "$report" >&2
cat "$work/backup.tar.gpg"
