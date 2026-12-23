#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# npm audit on web/package-lock.json, run in the same pinned node base as web/Dockerfile (lockfile only: no install, no scripts).
NODE_IMG="$(grep -m1 '^FROM node' web/Dockerfile | awk '{print $2}')"
docker run --rm -v "$ROOT/web:/src:ro" "$NODE_IMG" sh -c 'cd /tmp && cp /src/package.json /src/package-lock.json . && npm audit --package-lock-only --json' > "$OUT/npm-audit.json" || rc=$?
# npm audit: 0 clean, 1 vulnerabilities or an {"error":...} document, which summarize.py rejects
[[ ${rc:-0} -le 1 && -s "$OUT/npm-audit.json" ]] || { echo "npm audit failed (rc=${rc:-0})" >&2; exit 2; }
summarize npm-audit "$OUT/npm-audit.json" "npm audit (web/package-lock.json)"
