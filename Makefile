# Build entry point, the same locally and in CI (R16): the workflows only
# call these targets. Run `make help` for the list.
#
# NetBox for the tests is installed by `make netbox` into $(NETBOX_DIR)
# (needs PostgreSQL and Redis, see dev/ci/setup-netbox.sh).

SHELL := /bin/bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

PYTHON ?= python
NETBOX_VERSION ?= v4.7.7
NETBOX_DIR ?= $(CURDIR)/.ci/netbox
MANAGE = cd $(NETBOX_DIR)/netbox && $(PYTHON) manage.py

# The one version source (R11): netbox_netlens/__init__.py.
VERSION := $(shell sed -n "s/^__version__ = '\(.*\)'$$/\1/p" netbox_netlens/__init__.py)

# Browser tests: the server they drive and the user they log in as.
SERVER_ADDR ?= 127.0.0.1:8000
NETLENS_USER ?= ci
NETLENS_PASSWORD ?= ci-password

# Release.
REMOTE ?= origin
INTEGRATION_BRANCH ?= development
RELEASE_BRANCH ?= main

export NETBOX_VERSION NETBOX_DIR

.PHONY: help version requirements tools lint build netbox netbox-src test \
        browser-deps sample serve test-browser check-release publish release

help:  ## List the targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

version:  ## Print the package version
	@echo $(VERSION)

requirements:  ## Re-pin dev/requirements/*.txt (with hashes) from the .in files
	$(PYTHON) -m pip install --quiet pip-tools==7.7.0
	for f in tools browser; do \
	  $(PYTHON) -m piptools compile --quiet --generate-hashes --allow-unsafe --strip-extras \
	    --no-emit-index-url --output-file dev/requirements/$$f.txt dev/requirements/$$f.in; \
	done

tools:  ## Install the pinned lint/build/publish tools
	$(PYTHON) -m pip install --quiet --require-hashes -r dev/requirements/tools.txt

lint:  ## ruff + JS syntax check
	$(PYTHON) -m ruff check netbox_netlens dev
	for f in netbox_netlens/static/netbox_netlens/js/*.js; do node --check "$$f"; done

build:  ## Wheel + sdist in dist/, verified, with SHA256SUMS
	rm -rf dist build
	$(PYTHON) -m build
	$(PYTHON) -m twine check --strict dist/*
	$(PYTHON) dev/ci/check_dist.py dist $(VERSION)
	cd dist && sha256sum *.whl *.tar.gz > SHA256SUMS && cat SHA256SUMS

netbox-src:  ## Clone NetBox $(NETBOX_VERSION) into $(NETBOX_DIR) (if missing)
	[ -d "$(NETBOX_DIR)/.git" ] || git clone --quiet --depth 1 --branch "$(NETBOX_VERSION)" \
	  https://github.com/netbox-community/netbox.git "$(NETBOX_DIR)"

netbox: netbox-src  ## Install NetBox + this plugin and migrate
	PYTHON=$(PYTHON) dev/ci/setup-netbox.sh

test:  ## Unit tests (browser tests skip without a server)
	$(MANAGE) test netbox_netlens --noinput

browser-deps:  ## Install Playwright and Chromium (pinned)
	$(PYTHON) -m pip install --quiet --require-hashes -r dev/requirements/browser.txt
	$(PYTHON) -m playwright install --with-deps chromium

sample:  ## Load the sample networks and the test user (idempotent)
	$(MANAGE) netlens_load_sample --campus
	$(MANAGE) shell -c "from users.models import User; \
	  User.objects.filter(username='$(NETLENS_USER)').exists() or \
	  User.objects.create_superuser('$(NETLENS_USER)', 'ci@example.invalid', '$(NETLENS_PASSWORD)')"

serve:  ## Start NetBox on $(SERVER_ADDR) in the background and wait for it
	# Detached with its own stdin/stdout/stderr: holding the caller's pipe
	# open would hang whatever reads it (a CI step, `make serve | tail`).
	(cd $(NETBOX_DIR)/netbox && NETBOX_DEBUG=1 exec nohup $(PYTHON) manage.py runserver $(SERVER_ADDR) \
	  --noreload) < /dev/null > $(NETBOX_DIR)/runserver.log 2>&1 &
	for i in $$(seq 60); do curl -fs -o /dev/null http://$(SERVER_ADDR)/login/ && exit 0; sleep 2; done; \
	  tail -n 50 $(NETBOX_DIR)/runserver.log; exit 1

test-browser:  ## Browser tests against the server (they must run, not skip)
	cd $(NETBOX_DIR)/netbox && NETLENS_BASE_URL=http://$(SERVER_ADDR) NETLENS_USER=$(NETLENS_USER) \
	  NETLENS_PASSWORD=$(NETLENS_PASSWORD) NETLENS_UI_REQUIRED=1 \
	  $(PYTHON) manage.py test netbox_netlens.tests.test_ui_regression --noinput

# R12-R15. PR_TITLE/PR_SOURCE are set by CI on the release pull request;
# left empty (e.g. on the release branch) those two checks are skipped.
check-release:  ## Release checks: SemVer, tag not released yet, PR source + title
	@echo "version $(VERSION)"
	[[ "$(VERSION)" =~ ^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$$ ]] || \
	  { echo "::error::version '$(VERSION)' is not SemVer"; exit 1; }
	if git ls-remote --exit-code --tags $(REMOTE) "refs/tags/v$(VERSION)" >/dev/null; then \
	  echo "::error::v$(VERSION) is already released: bump __version__ in netbox_netlens/__init__.py"; exit 1; fi
	if [ -n "$${PR_SOURCE:-}" ] && [ "$$PR_SOURCE" != "$(INTEGRATION_BRANCH)" ]; then \
	  echo "::error::releases come from $(INTEGRATION_BRANCH), not $$PR_SOURCE"; exit 1; fi
	if [ -n "$${PR_TITLE+set}" ] && [ "$$PR_TITLE" != "Release v$(VERSION)" ]; then \
	  echo "::error::the pull request title must be 'Release v$(VERSION)'"; exit 1; fi
	@echo "release checks passed"

# Credentials only from the environment (R30): on CI PyPI trusted publishing
# (OIDC), locally TWINE_PASSWORD. Never on the command line.
publish:  ## Upload dist/ to PyPI
	$(PYTHON) -m twine upload --non-interactive dist/*.whl dist/*.tar.gz

release:  ## Tag v$(VERSION) and create the GitHub release (after publish)
	git -c user.name="$${GIT_USER_NAME:-github-actions[bot]}" \
	    -c user.email="$${GIT_USER_EMAIL:-41898282+github-actions[bot]@users.noreply.github.com}" \
	    tag -a "v$(VERSION)" -m "Release v$(VERSION)"
	git push $(REMOTE) "v$(VERSION)"
	flags=""; case "$(VERSION)" in *-*) flags="--prerelease";; esac; \
	gh release create "v$(VERSION)" dist/*.whl dist/*.tar.gz dist/SHA256SUMS \
	  --title "NetLens $(VERSION)" --generate-notes --verify-tag $$flags
