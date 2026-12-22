# Corroborate: one on-demand command per check. `make help` lists everything.
# All targets run from the repo root and only call the scripts under tests/scripts/ (docker-only tools, pinned by digest).
# Nothing here deploys anywhere: up-* start LOCAL stacks, there is no push/promote target by design.
SHELL := /usr/bin/env bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

STATIC := tests/scripts/static
FAIL_ON ?= HIGH
export FAIL_ON

.PHONY: help test-api test-web test-unit test-edge static scan-pip scan-npm scan-osv scan-images \
        lint-docker sast-bandit sast-semgrep secrets compose-config up-dev down-dev up-staging-local

help: ## list every target
	@awk 'BEGIN{FS=":.*## "} /^[a-zA-Z0-9_-]+:.*## /{printf "  make %-18s %s\n",$$1,$$2}' $(MAKEFILE_LIST)
	@echo; echo "  FAIL_ON=LOW|MEDIUM|HIGH|CRITICAL sets the scanner threshold (default HIGH). Scan output: \$$STATIC_OUT (default /tmp/corroborate-static)."

## ---- tests -------------------------------------------------------------------------------------------------------
test-api: ## API unit tests (docker build --target test; no network)
	tests/scripts/test.sh

test-web: ## web typecheck + vitest + build (npm ci first if node_modules is missing)
	cd web && { [ -d node_modules ] || npm ci; } && npm run typecheck && npm test && npm run build

test-unit: test-api test-web ## all unit tests (api + web)

test-edge: ## edge suite against the PUBLIC dev edge (stack must be up: make up-dev, then tests/scripts/export-ca.sh)
	tests/scripts/test.sh --edge

## ---- static analysis ---------------------------------------------------------------------------------------------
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
	docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.dev.yml config >/dev/null && echo "dev ok"; \
	for e in staging prod; do \
	  sed -e 's/^PUBLIC_HOST=$$/PUBLIC_HOST=x.example.org/;s/^PUBLIC_HOSTPORT=$$/PUBLIC_HOSTPORT=x.example.org/' \
	      -e 's/^ACME_EMAIL=$$/ACME_EMAIL=ops@example.org/;s/^KC_SMTP_HOST=$$/KC_SMTP_HOST=smtp.example.org/' \
	      -e 's/^KC_SMTP_FROM=$$/KC_SMTP_FROM=noreply@example.org/' .env.$$e.example > "$$d/env.$$e"; \
	  docker compose --env-file "$$d/env.$$e" -f docker-compose.yml -f docker-compose.$$e.yml config >/dev/null && echo "$$e ok"; \
	done

up-dev: ## start the DEV stack locally (needs .env: run scripts/init-secrets.sh once)
	@[ -f .env ] || { echo "no .env: run scripts/init-secrets.sh first" >&2; exit 1; }
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

down-dev: ## stop the DEV stack (keeps volumes)
	docker compose -f docker-compose.yml -f docker-compose.dev.yml down

up-staging-local: ## start the STAGING overlay on THIS machine (needs .env.staging + secrets/staging; see docs/environments.md)
	@[ -f .env.staging ] || { echo "no .env.staging (cp .env.staging.example .env.staging, fill it)" >&2; exit 1; }
	docker compose --env-file .env.staging -f docker-compose.yml -f docker-compose.staging.yml up -d --build
