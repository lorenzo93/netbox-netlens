#!/bin/bash
# Install NetBox next to this plugin and configure it for the test suites.
#
# Used by .github/workflows/ci.yml; also works locally against any
# PostgreSQL + Redis. Environment:
#   NETBOX_VERSION  NetBox git tag            (default v4.7.7)
#   NETBOX_DIR      where to clone NetBox     (default ./.ci/netbox)
#   DB_HOST/DB_USER/DB_PASSWORD/DB_NAME, REDIS_HOST
# Prints nothing secret: the SECRET_KEY is random per run.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
NETBOX_VERSION=${NETBOX_VERSION:-v4.7.7}
NETBOX_DIR=${NETBOX_DIR:-$ROOT/.ci/netbox}

if [ ! -d "$NETBOX_DIR/.git" ]; then
  git clone --quiet --depth 1 --branch "$NETBOX_VERSION" \
    https://github.com/netbox-community/netbox.git "$NETBOX_DIR"
fi

python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r "$NETBOX_DIR/requirements.txt"
python -m pip install --quiet -e "$ROOT"

SECRET_KEY=$(python -c 'import secrets; print(secrets.token_urlsafe(60))')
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
python manage.py migrate --no-input --verbosity 0
echo "NetBox $NETBOX_VERSION ready in $NETBOX_DIR"
