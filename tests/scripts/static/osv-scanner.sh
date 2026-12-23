#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# osv-scanner on api/requirements.txt and web/package-lock.json (OSV.dev; fixed versions from the advisory ranges).
rc=0
for t in api/requirements.txt web/package-lock.json; do
  n=$(echo "$t" | tr '/.' '--')
  # osv-scanner: 0 clean, 1 vulnerabilities; 127 (error), 128 (no packages) and the rest are tool errors
  o=0
  docker run --rm -v "$ROOT:/src:ro" "$OSV_IMG" scan source --format json -L "/src/$t" > "$OUT/osv-$n.json" 2>"$OUT/osv-$n.err" || o=$?
  [[ $o -le 1 && -s "$OUT/osv-$n.json" ]] || { cat "$OUT/osv-$n.err" >&2; echo "osv-scanner failed on $t (rc=$o)" >&2; exit 2; }
  s=0; summarize osv "$OUT/osv-$n.json" "osv-scanner ($t)" || s=$?
  [[ $s -le 1 ]] || exit 2
  (( s > rc )) && rc=$s
done
exit $rc
