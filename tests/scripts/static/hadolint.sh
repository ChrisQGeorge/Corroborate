#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# hadolint on api/Dockerfile and web/Dockerfile (config: .hadolint.yaml).
rc=0
for d in api web; do
  # hadolint exits 0 (clean) or 1 (findings); anything else, or no JSON, is a tool error.
  h=0
  docker run --rm -i -v "$ROOT/.hadolint.yaml:/.hadolint.yaml:ro" "$HADOLINT_IMG" hadolint --config /.hadolint.yaml -f json - < "$d/Dockerfile" \
    > "$OUT/hadolint-$d.raw" || h=$?
  [[ $h -le 1 && -s "$OUT/hadolint-$d.raw" ]] || { echo "hadolint failed on $d/Dockerfile (rc=$h)" >&2; exit 2; }
  [[ $h == 0 || "$(tr -d '[:space:]' < "$OUT/hadolint-$d.raw")" != "[]" ]] || { echo "hadolint failed on $d/Dockerfile without a finding" >&2; exit 2; }
  sed "s#\"file\":\"-\"#\"file\":\"$d/Dockerfile\"#g" "$OUT/hadolint-$d.raw" > "$OUT/hadolint-$d.json"
  s=0; summarize hadolint "$OUT/hadolint-$d.json" "hadolint ($d/Dockerfile)" || s=$?
  [[ $s -le 1 ]] || exit 2
  (( s > rc )) && rc=$s
done
exit $rc
