#!/usr/bin/env bash
# Copies Caddy's local ROOT CERTIFICATE (public part only) out of the running caddy container to ./caddy-root-ca.crt.
# Trust it once: Windows: certutil -addstore -user Root caddy-root-ca.crt   (or double-click -> Trusted Root Certification Authorities)
#                Linux (Debian/Ubuntu): sudo cp caddy-root-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates
#                Firefox keeps its own store: Settings > Privacy > Certificates > Import.
# ENV_FILE=<file> targets an isolated instance and writes to its EDGE_CA (tests/stack/README.md).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
if [[ -n "${ENV_FILE:-}" ]]; then
  [[ "$ENV_FILE" == */* ]] || ENV_FILE="./$ENV_FILE"
  set -a; . "$ENV_FILE"; set +a
fi
OUT="${EDGE_CA:-./caddy-root-ca.crt}"
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt "$OUT"
chmod 644 "$OUT"
openssl x509 -in "$OUT" -noout -subject -enddate -fingerprint -sha256
echo "wrote $(realpath "$OUT")"
