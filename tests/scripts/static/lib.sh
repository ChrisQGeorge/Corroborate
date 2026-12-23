#!/usr/bin/env bash
# Shared helpers for the static scanners. Source it; do not run it.
# Pins: every scanner image is referenced by digest (resolved 2026-12-21/22 from :latest; versions in comments).
# To bump: `docker buildx imagetools inspect <image>:<tag>`, paste the digest, run run-all.sh, commit.
set -euo pipefail
STATIC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$STATIC_DIR/../../.." && pwd)"
OUT="${STATIC_OUT:-${TMPDIR:-/tmp}/corroborate-static}"
mkdir -p "$OUT"
# Fail threshold: LOW | MEDIUM | HIGH | CRITICAL (findings at or above it => exit 1). Default HIGH.
FAIL_ON="${FAIL_ON:-HIGH}"
TRIVY_IMG="aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"                # trivy 0.77.0
OSV_IMG="ghcr.io/google/osv-scanner@sha256:d643fe87a1690564aad3675d994a2b602b03ac8284f54ee832b2222d0c0c2612"     # osv-scanner 2.8.0
HADOLINT_IMG="hadolint/hadolint@sha256:fcfb13bca1f605f3eb57d6afe57feb3451d1d4cbdfee1d3bdeeb3e7275b0f569"         # hadolint 2.17.0
GITLEAKS_IMG="zricethezav/gitleaks@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f"      # gitleaks 8.30.1
SEMGREP_IMG="semgrep/semgrep@sha256:2408c330d17e5454690bb878ecbe48161ca20dca131c763128f0dc4b01e27d40"            # semgrep 1.189.0
# pip-audit / bandit have no official image: run them in the same pinned python base the api Dockerfile uses, tool versions pinned.
PY_IMG="python:3.13-slim@sha256:608ead88b4be5e5f73e861b3fc7cc07076c9565a907051140a252e4d7be36534"
PIP_AUDIT_VER="2.10.1"
BANDIT_VER="1.9.4"

need_docker() { command -v docker >/dev/null || { echo "docker is required" >&2; exit 2; }; }

# summarize <tool> <json-file> [title]  -> markdown to $GITHUB_STEP_SUMMARY (or stdout); returns 1 if findings >= FAIL_ON
summarize() {
  local rc=0
  python3 -I "$STATIC_DIR/summarize.py" "$1" "$2" --fail-on "$FAIL_ON" --title "${3:-$1}" > "$OUT/$1.md" || rc=$?
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then cat "$OUT/$1.md" >> "$GITHUB_STEP_SUMMARY"; fi
  cat "$OUT/$1.md"
  return $rc
}

# Images to scan: pinned compose images + Dockerfile FROMs. `compose config` needs the env files; dummy values suffice for --images.
compose_images() {
  local f imgs
  for f in docker-compose.yml docker-compose.dev.yml; do
    [[ -f "$ROOT/$f" ]] || continue
    imgs=$(cd "$ROOT" && PUBLIC_HOSTPORT=x HSTS_VALUE=x docker compose -f "$f" config --images 2>/dev/null) || imgs=$(grep -hE '^\s+image:' "$ROOT/$f" | awk '{print $2}')
    echo "$imgs"
  done | grep -v '^$' | sort -u
}
