#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# trivy config (IaC misconfiguration): api/Dockerfile, web/Dockerfile, docker-compose*.yml, keycloak/ and oauth2-proxy/ dirs are scanned as files.
# Ignore file: .trivyignore (shared with trivy-images.sh; every entry needs reason + expires; check-ignores.sh enforces it). Threshold: FAIL_ON.
# Exit 0 clean, 1 findings >= FAIL_ON, 2 tool error.
bash "$STATIC_DIR/check-ignores.sh" "$ROOT/.trivyignore" || exit 2
# Copy only the IaC files into a scratch dir so secrets/, .env and the rest of the tree are never mounted.
scan="$OUT/trivy-config-src"; rm -rf "$scan"; mkdir -p "$scan/api" "$scan/web"
cp api/Dockerfile "$scan/api/"; cp web/Dockerfile "$scan/web/"; cp docker-compose*.yml "$scan/"
rc=0
docker run --rm -v "$scan:/src:ro" -v "$ROOT/.trivyignore:/.trivyignore:ro" -v "$OUT/trivy-cache:/root/.cache" \
  "$TRIVY_IMG" config --quiet --format json --ignorefile /.trivyignore --severity LOW,MEDIUM,HIGH,CRITICAL /src > "$OUT/trivy-config.json" || { echo "trivy config failed" >&2; exit 2; }
# both Dockerfiles must appear in the report, or nothing was checked
python3 -I -c 'import json,sys; t={r.get("Target") for r in json.load(open(sys.argv[1])).get("Results") or []}; sys.exit(0 if {"api/Dockerfile","web/Dockerfile"} <= t else 1)' "$OUT/trivy-config.json" \
  || { echo "trivy config did not scan the Dockerfiles" >&2; exit 2; }
summarize trivy "$OUT/trivy-config.json" "Trivy config (Dockerfiles + compose)" || rc=$?
exit $rc
