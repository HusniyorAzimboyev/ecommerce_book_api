#!/usr/bin/env bash
# Restores a database dump (read from stdin) into a throwaway PostgreSQL
# container, prints row counts from it and from the live database, and removes
# the container. The container has no network and the live database is only read.
set -Eeuo pipefail
umask 077

APP_DIR="${APP_DIR:-$HOME/ecommerce_book_api}"
WORK_BASE="${WORK_BASE:-/var/tmp}"
DOCKER="${DOCKER:-sudo docker}"
IMAGE="${IMAGE:-postgres:16-alpine}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"

die() { echo "restore test failed: $*" >&2; exit 1; }

name="bj-restore-test-$$-$RANDOM"
work="$(mktemp -d "$WORK_BASE/bj-restore.XXXXXX")"
cleanup() {
    $DOCKER rm --force --volumes "$name" </dev/null >/dev/null 2>&1 || true
    rm -rf "$work"
}
trap cleanup EXIT

cat >"$work/db.dump"
[ -s "$work/db.dump" ] || die "no database dump on stdin"

# The memory limit keeps the test from squeezing the live site.
$DOCKER run --detach --name "$name" --network none --memory 192m \
    -e POSTGRES_USER=app -e POSTGRES_DB=restore_test -e POSTGRES_HOST_AUTH_METHOD=trust \
    "$IMAGE" </dev/null >/dev/null

# Ask over TCP: the image's setup server only listens on the socket.
ready=
for _ in $(seq 1 60); do
    if $DOCKER exec "$name" pg_isready -q -h 127.0.0.1 -U app -d restore_test </dev/null; then
        ready=1
        break
    fi
    sleep 1
done
[ -n "$ready" ] || die "the temporary database did not start"

cat "$work/db.dump" | $DOCKER exec -i "$name" pg_restore -U app -d restore_test --no-owner --exit-on-error
cat "$SCRIPT_DIR/counts.sql" |
    $DOCKER exec -i "$name" psql -U app -d restore_test -qAt -v ON_ERROR_STOP=1 |
    sed 's/^/restored /'

cd "$APP_DIR"
cat "$SCRIPT_DIR/counts.sql" |
    $DOCKER compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -qAt -v ON_ERROR_STOP=1' |
    sed 's/^/live /'
echo "live files $($DOCKER compose exec -T web find /app/media /app/private -type f </dev/null | wc -l)"
