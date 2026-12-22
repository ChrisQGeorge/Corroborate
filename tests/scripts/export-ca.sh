#!/usr/bin/env bash
# Copies Caddy's local ROOT CERTIFICATE (public part only) out of the running caddy container to ./caddy-root-ca.crt.
# Trust it once: Windows: certutil -addstore -user Root caddy-root-ca.crt   (or double-click -> Trusted Root Certification Authorities)
#                Linux (Debian/Ubuntu): sudo cp caddy-root-ca.crt /usr/local/share/ca-certificates/ && sudo update-ca-certificates
#                Firefox keeps its own store: Settings > Privacy > Certificates > Import.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
docker compose cp caddy:/data/caddy/pki/authorities/local/root.crt ./caddy-root-ca.crt
chmod 644 caddy-root-ca.crt
openssl x509 -in caddy-root-ca.crt -noout -subject -enddate -fingerprint -sha256
echo "wrote $(pwd)/caddy-root-ca.crt"
