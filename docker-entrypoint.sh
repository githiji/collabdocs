#!/bin/sh
set -eu

python - <<'PY'
import os
import time

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django

django.setup()

from django.db import connections
from django.db.utils import OperationalError

attempts = 30
try:
    for attempt in range(attempts):
        try:
            connections["default"].ensure_connection()
            print("Database connection is ready.", flush=True)
            break
        except OperationalError as error:
            if attempt + 1 == attempts:
                raise SystemExit(
                    "Database did not become available within 60 seconds."
                ) from error
            print("Waiting for the database...", flush=True)
            time.sleep(2)
finally:
    connections.close_all()
PY

case "${RUN_MIGRATIONS:-true}" in
    1|true|TRUE|True)
        python manage.py migrate --noinput
        ;;
    0|false|FALSE|False)
        ;;
    *)
        echo "RUN_MIGRATIONS must be true or false." >&2
        exit 2
        ;;
esac

exec "$@"
