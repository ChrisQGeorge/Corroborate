#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# Trivy on (1) the built api/web images and (2) every pinned image in the compose files (parsed from `docker compose config --images`).
# Usage: trivy-images.sh [--no-build] [--only-built|--only-pinned]
# Ignore file: .trivyignore (every entry needs a reason and an expiry comment; see the file header).
build=1; scope=all
for a in "$@"; do case $a in --no-build) build=0;; --only-built) scope=built;; --only-pinned) scope=pinned;; esac; done
imgs=()
tag="${SCAN_TAG:-static-scan}"   # set SCAN_TAG when two scans share a docker host
die() { echo "trivy-images: $*" >&2; exit 2; }
if [[ $scope != pinned ]]; then
  if [[ $build == 1 ]]; then
    docker build -q --target runtime -t "corroborate-api:$tag" api >/dev/null || die "api image did not build"
    docker build -q -t "corroborate-web:$tag" web >/dev/null || die "web image did not build"
    docker build -q -t "corroborate-keycloak:$tag" keycloak >/dev/null || die "keycloak image did not build"
  fi
  imgs+=("corroborate-api:$tag" "corroborate-web:$tag" "corroborate-keycloak:$tag")
fi
if [[ $scope != built ]]; then
  pinned="$(compose_images)" || die "cannot list the compose images"
  while IFS= read -r i; do imgs+=("$i"); done <<<"$pinned"
fi
bash "$STATIC_DIR/check-ignores.sh" "$ROOT/.trivyignore" || exit 2
rc=0; n=0
for img in "${imgs[@]}"; do
  n=$((n+1)); f="$OUT/trivy-$n.json"
  docker run --rm -v /var/run/docker.sock:/var/run/docker.sock:ro -v "$ROOT/.trivyignore:/.trivyignore:ro" -v "$OUT/trivy-cache:/root/.cache" \
    "$TRIVY_IMG" image --quiet --format json --ignorefile /.trivyignore --scanners vuln --pkg-types os,library "$img" > "$f" || die "trivy failed on $img"
  src=0; summarize trivy "$f" "Trivy: $img" || src=$?
  case $src in 0) ;; 1) rc=1 ;; *) die "unreadable trivy report for $img" ;; esac
done
exit $rc
