#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# osv-scanner on api/requirements.txt and web/package-lock.json (OSV.dev; fixed versions from the advisory ranges).
rc=0
for t in api/requirements.txt web/package-lock.json; do
  n=$(echo "$t" | tr '/.' '--')
  docker run --rm -v "$ROOT:/src:ro" "$OSV_IMG" scan source --format json -L "/src/$t" > "$OUT/osv-$n.json" 2>"$OUT/osv-$n.err" || [[ -s "$OUT/osv-$n.json" ]] || { cat "$OUT/osv-$n.err" >&2; exit 2; }
  summarize osv "$OUT/osv-$n.json" "osv-scanner ($t)" || rc=1
done
exit $rc
