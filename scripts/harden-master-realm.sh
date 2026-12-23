#!/usr/bin/env bash
# Hardens Keycloak's `master` realm, which the realm import does not cover. Idempotent.
#   scripts/harden-master-realm.sh                      apply (or report "already hardened")
#   scripts/harden-master-realm.sh --check              verify only; exit 1 on drift
#   scripts/harden-master-realm.sh --delete-ops-client  apply, then delete the client named by KC_OPS_CLIENT_ID
# ENV_FILE=<file> selects the environment (default ./.env); it must hold COMPOSE_FILE, or COMPOSE_FILE is set in the shell.
# KC_OPS_CLIENT_ID / KC_OPS_CLIENT_SECRET: a temporary admin client for recovery (printed procedure on drift).
# Secrets are read inside the keycloak container or passed by variable name or stdin, never as host process arguments.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
ENV_FILE="${ENV_FILE:-./.env}"; [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
[[ -f "$ENV_FILE" ]] || { echo "FAIL: $ENV_FILE missing" >&2; exit 2; }
compose_file="${COMPOSE_FILE:-}"
set -a; . "$ENV_FILE"; set +a
[[ -z "$compose_file" ]] || export COMPOSE_FILE="$compose_file"
export HARDEN_ENV_FILE="$ENV_FILE"
exec python3 -I scripts/harden-master-realm.py "$@"
