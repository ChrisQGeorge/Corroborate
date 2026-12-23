#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# Trivy on (1) the built api/web images and (2) every pinned image in the compose files (parsed from `docker compose config --images`).
# Usage: trivy-images.sh [--no-build] [--only-built|--only-pinned]
# Ignore file: .trivyignore (every entry needs a reason and an expiry comment; see the file header).
build=1; scope=all
for a in "$@"; do case $a in --no-build) build=0;; --only-built) scope=built;; --only-pinned) scope=pinned;; esac; done
imgs=()
if [[ $scope != pinned ]]; then
  if [[ $build == 1 ]]; then
    docker build -q --target runtime -t corroborate-api:static-scan api >/dev/null
    docker build -q -t corroborate-web:static-scan web >/dev/null
    docker build -q -t corroborate-keycloak:static-scan keycloak >/dev/null
  fi
  imgs+=(corroborate-api:static-scan corroborate-web:static-scan corroborate-keycloak:static-scan)
fi
[[ $scope == built ]] || while IFS= read -r i; do imgs+=("$i"); done < <(compose_images)
bash "$STATIC_DIR/check-ignores.sh" "$ROOT/.trivyignore" || exit 2
rc=0; n=0
for img in "${imgs[@]}"; do
  n=$((n+1)); f="$OUT/trivy-$n.json"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock:ro -v "$ROOT/.trivyignore:/.trivyignore:ro" -v "$OUT/trivy-cache:/root/.cache" \
    "$TRIVY_IMG" image --quiet --format json --ignorefile /.trivyignore --scanners vuln --pkg-types os,library "$img" > "$f" || { echo "trivy failed on $img" >&2; exit 2; }
  summarize trivy "$f" "Trivy: $img" || rc=1
done
exit $rc
