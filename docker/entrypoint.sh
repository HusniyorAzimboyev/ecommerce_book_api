#!/bin/sh
set -e

# Wait for PostgreSQL to accept connections (only when a DATABASE_URL is set).
if [ -n "${DATABASE_URL}" ]; then
    echo "Waiting for the database..."
    python - <<'PY'
import os
import sys
import time

import dj_database_url
import psycopg2

url = os.environ.get("DATABASE_URL")
if not url or not url.startswith("postgres"):
    sys.exit(0)

cfg = dj_database_url.parse(url)
last_error = None
for attempt in range(1, 31):
    try:
        conn = psycopg2.connect(
            dbname=cfg.get("NAME"),
            user=cfg.get("USER"),
            password=cfg.get("PASSWORD"),
            host=cfg.get("HOST"),
            port=cfg.get("PORT"),
        )
        conn.close()
        print("Database is ready.")
        break
    except Exception as exc:  # noqa: BLE001
        last_error = exc
        print(f"Database not ready ({attempt}/30): {exc}")
        time.sleep(2)
else:
    print(f"Database did not become ready in time: {last_error}", file=sys.stderr)
    sys.exit(1)
PY
fi

if [ "${RUN_MIGRATIONS:-1}" = "1" ]; then
    echo "Applying database migrations..."
    python manage.py migrate --noinput
fi

if [ "${COLLECT_STATIC:-1}" = "1" ]; then
    echo "Collecting static files..."
    python manage.py collectstatic --noinput
fi

exec "$@"
