# Corroborate: one on-demand command per check. `make help` lists everything.
# All targets run from the repo root and only call the scripts under tests/ (docker tools pinned by digest).
# The test-live-* and test-edge-stack targets build throwaway instances (tests/stack/README.md), never the dev stack.
# Nothing here deploys anywhere: up-* start LOCAL stacks, there is no push/promote target by design.
SHELL := /usr/bin/env bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

STATIC := tests/scripts/static
RUN_LIVE := tests/stack/run-live.sh
RELAXED := tests/stack/stack.sh run --file tests/stack/relaxed-limits.yml -- $(RUN_LIVE)
# The gating live suites, one instance each. test-live runs them in turn; CI runs one job per entry.
LIVE := test-live-stack test-live-identity test-live-network test-live-keycloak test-live-permissions \
        test-live-admin test-live-limits test-live-alerts test-live-rotate test-backup test-live-upgrade \
        test-live-accounts-core test-live-accounts-recovery test-live-accounts-passkey
FAIL_ON ?= HIGH
export FAIL_ON

.PHONY: help test-api test-web test-unit test-config test-edge test-edge-stack test-live test-live-timing $(LIVE) static test-scan-gates scan-pip scan-npm scan-osv scan-images \
        lint-docker sast-bandit sast-semgrep secrets compose-config up-dev down-dev up-staging-local

help: ## list every target
	@awk 'BEGIN{FS=":.*## "} /^[a-zA-Z0-9_-]+:.*## /{printf "  make %-28s %s\n",$$1,$$2}' $(MAKEFILE_LIST)
	@echo; echo "  FAIL_ON=LOW|MEDIUM|HIGH|CRITICAL sets the scanner threshold (default HIGH). Scan output: \$$STATIC_OUT (default /tmp/corroborate-static)."

## ---- tests -------------------------------------------------------------------------------------------------------
test-api: ## API unit tests (docker build --target test; no network)
	tests/scripts/test.sh

test-web: ## web typecheck + vitest + build (npm ci first if node_modules is missing)
	cd web && { [ -d node_modules ] || npm ci; } && npm run typecheck && npm test && npm run build

test-unit: test-api test-web ## all unit tests (api + web)

test-config: ## config invariants: Caddy, networks, alerting, oauth2-proxy, Keycloak, rate limit, supply chain
	$(STATIC)/run-all.sh --only caddy,compose,oauth2-proxy,keycloak
	source $(STATIC)/lib.sh; docker run --rm -e PIP_DISABLE_PIP_VERSION_CHECK=1 -e PYTHONDONTWRITEBYTECODE=1 -v "$$PWD:/repo:ro" "$$PY_IMG" sh -c \
	  'pip install -q --root-user-action=ignore -r /repo/tests/config/requirements.txt >/dev/null && cd /tmp && python -m pytest --noconftest -p no:cacheprovider -q /repo/tests/config/test_ratelimit.py /repo/tests/config/test_supply_chain.py'

test-edge: ## edge suite against the PUBLIC dev edge (stack must be up: make up-dev, then tests/scripts/export-ca.sh)
	tests/scripts/test.sh --edge

## ---- live suites on isolated instances ---------------------------------------------------------------------------
test-edge-stack: ## seed user, smoke login and edge suite on a throwaway instance
	tests/stack/stack.sh run --label edge -- sh -c 'tests/scripts/seed-test-user.sh && tests/scripts/smoke-login.sh && tests/scripts/test.sh --edge'

test-live: $(LIVE) ## every gating live suite in turn (each also runs alone: the targets below)

test-live-stack: ## the isolated-stack helper itself
	$(RUN_LIVE) tests/stack/test_stack_helper.py tests/stack/test_stack_subnets.py tests/stack/test_stack_live.py

test-live-identity: ## account ids come from the Keycloak sub
	$(RUN_LIVE) tests/stack/test_identity_live.py

test-live-network: ## network isolation between services
	$(RUN_LIVE) tests/stack/test_network_isolation_live.py

test-live-keycloak: ## running Keycloak version and enabled features
	$(RUN_LIVE) tests/stack/test_keycloak_version_live.py

test-live-permissions: ## role x route table through the edge
	$(RELAXED) tests/stack/test_permissions_live.py

test-live-admin: ## administration absent from the public edge; master realm hardening
	$(RUN_LIVE) tests/stack/test_edge_admin_live.py

test-live-limits: ## rate, size and time limits with the shipped values
	$(RUN_LIVE) tests/stack/test_edge_limits_live.py

test-live-alerts: ## login-failure and privileged-access alerts, read from Mailpit
	$(RELAXED) tests/stack/test_alerts_live.py

test-live-rotate: ## secret rotation on a dev instance
	STACK_ENV=none $(RUN_LIVE) tests/stack/test_rotate_secrets_live.py

test-backup: ## real backup and restore between two throwaway instances (needs gpg)
	tests/backup/test-backup-restore.sh

test-live-upgrade: ## Keycloak upgrade rehearsal on a copied volume (needs full git history)
	tests/stack/upgrade-keycloak.sh

test-live-accounts-core: ## identical responses, lockout, cookies, sessions, one-time codes, passkey in a browser
	tests/live/accounts/run.sh core

test-live-accounts-recovery: ## reset, password and email change, Remember Me, sign out everywhere, realm settings
	tests/live/accounts/run.sh recovery

test-live-accounts-passkey: ## moderator and admin passkey rules
	tests/live/accounts/run.sh passkey

test-live-timing: ## login and reset response times; a measurement, not part of test-live or CI
	tests/live/accounts/run.sh timing

## ---- static analysis ---------------------------------------------------------------------------------------------
test-scan-gates: ## the scan scripts report findings and fail on a broken run (needs docker and git)
	python3 -I -m unittest discover -s $(STATIC) -p 'test_scan_gates.py'

static: ## every scanner below, one summary table (exit 1 findings, 2 tool error)
	$(STATIC)/run-all.sh

scan-pip: ## pip-audit: Python dependency CVEs, with fixed versions
	$(STATIC)/run-all.sh --only pip-audit

scan-npm: ## npm audit: web dependency CVEs
	$(STATIC)/run-all.sh --only npm-audit

scan-osv: ## osv-scanner: all lockfiles against OSV
	$(STATIC)/run-all.sh --only osv-scanner

scan-images: ## trivy: CVEs in every pinned/built image
	$(STATIC)/run-all.sh --only trivy-images

lint-docker: ## hadolint on every Dockerfile
	$(STATIC)/run-all.sh --only hadolint

sast-bandit: ## bandit on api/app
	$(STATIC)/run-all.sh --only bandit

sast-semgrep: ## semgrep on api/app + web/src (pulls rules from the registry: needs network)
	$(STATIC)/run-all.sh --only semgrep

secrets: ## gitleaks over full git history (never prints a secret value)
	$(STATIC)/run-all.sh --only gitleaks

## ---- compose -----------------------------------------------------------------------------------------------------
compose-config: ## render dev, staging and prod with throwaway values (no secrets, no stack, nothing written outside /tmp)
	@d=$$(mktemp -d); trap 'rm -rf "$$d"' EXIT; \
	STATIC_OUT="$$d" $(STATIC)/compose.sh --render "$$d"; \
	echo "dev, staging, prod ok"

up-dev: ## start the DEV stack locally (needs .env: run scripts/init-secrets.sh once)
	@[ -f .env ] || { echo "no .env: run scripts/init-secrets.sh first" >&2; exit 1; }
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

down-dev: ## stop the DEV stack (keeps volumes)
	docker compose -f docker-compose.yml -f docker-compose.dev.yml down

up-staging-local: ## start the STAGING overlay on THIS machine (needs .env.staging + secrets/staging; see docs/environments.md)
	@[ -f .env.staging ] || { echo "no .env.staging (cp .env.staging.example .env.staging, fill it)" >&2; exit 1; }
	docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build
