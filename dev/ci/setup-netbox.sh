#!/bin/bash
# Install the NetBox in $NETBOX_DIR (cloned by `make netbox-src`) with this
# plugin, configure it for the test suites and migrate. Called by
# `make netbox`; safe to re-run (R22). Needs PostgreSQL + Redis. Environment:
#   NETBOX_DIR      the NetBox checkout       (default ./.ci/netbox)
#   PYTHON          interpreter               (default python)
#   DB_HOST/DB_USER/DB_PASSWORD/DB_NAME, REDIS_HOST
# Prints nothing secret: the SECRET_KEY is random per run.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
NETBOX_DIR=${NETBOX_DIR:-$ROOT/.ci/netbox}
PYTHON=${PYTHON:-python}

if [ ! -f "$NETBOX_DIR/requirements.txt" ]; then
  echo "NetBox not found in $NETBOX_DIR: run 'make netbox-src' first" >&2
  exit 1
fi

"$PYTHON" -m pip install --quiet -r "$NETBOX_DIR/requirements.txt"
"$PYTHON" -m pip install --quiet -e "$ROOT"

SECRET_KEY=$("$PYTHON" -c 'import secrets; print(secrets.token_urlsafe(60))')
cat > "$NETBOX_DIR/netbox/netbox/configuration.py" <<EOF
import os

ALLOWED_HOSTS = ['*']
DATABASE = {
    'ENGINE': 'django.db.backends.postgresql',
    'NAME': '${DB_NAME:-netbox}',
    'USER': '${DB_USER:-netbox}',
    'PASSWORD': '${DB_PASSWORD:-netbox}',
    'HOST': '${DB_HOST:-localhost}',
    'PORT': '',
}
REDIS = {
    'tasks': {'HOST': '${REDIS_HOST:-localhost}', 'PORT': 6379, 'DATABASE': 0, 'SSL': False},
    'caching': {'HOST': '${REDIS_HOST:-localhost}', 'PORT': 6379, 'DATABASE': 1, 'SSL': False},
}
SECRET_KEY = '${SECRET_KEY}'
# Only the server for the browser tests runs with NETBOX_DEBUG=1, so that
# runserver serves the static files. The test runner must not: from NetBox
# 4.7.7 (django-debug-toolbar 9) DEBUG under "manage.py test" is an error.
DEBUG = os.environ.get('NETBOX_DEBUG') == '1'
PLUGINS = ['netbox_netlens']
PLUGINS_CONFIG = {'netbox_netlens': {}}
EOF

cd "$NETBOX_DIR/netbox"
"$PYTHON" manage.py migrate --no-input --verbosity 0
echo "NetBox ready in $NETBOX_DIR"
