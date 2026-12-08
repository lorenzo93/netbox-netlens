#!/bin/bash
# Install the repo's pre-commit hook. Run from anywhere: dev/install-hooks.sh
set -e
ROOT=$(git rev-parse --show-toplevel)
cp "$ROOT/dev/pre-commit" "$ROOT/.git/hooks/pre-commit"
chmod +x "$ROOT/.git/hooks/pre-commit"
echo "pre-commit hook installed"