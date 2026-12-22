#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# hadolint on api/Dockerfile and web/Dockerfile (config: .hadolint.yaml).
rc=0
for d in api web; do
  docker run --rm -i -v "$ROOT/.hadolint.yaml:/.hadolint.yaml:ro" "$HADOLINT_IMG" hadolint --config /.hadolint.yaml -f json - < "$d/Dockerfile" \
    | sed "s#\"file\":\"-\"#\"file\":\"$d/Dockerfile\"#g" > "$OUT/hadolint-$d.json" || true
  [[ -s "$OUT/hadolint-$d.json" ]] || echo '[]' > "$OUT/hadolint-$d.json"
  summarize hadolint "$OUT/hadolint-$d.json" "hadolint ($d/Dockerfile)" || rc=1
done
exit $rc
