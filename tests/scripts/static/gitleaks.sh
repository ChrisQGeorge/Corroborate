#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# gitleaks over the full history of the checked-out branch (config: .gitleaks.toml). In CI the checkout needs fetch-depth: 0.
docker run --rm -v "$ROOT:/repo:ro" "$GITLEAKS_IMG" git /repo --config /repo/.gitleaks.toml --report-format json --report-path /dev/stdout --no-banner --log-level error --exit-code 0 > "$OUT/gitleaks.json" 2>"$OUT/gitleaks.err" || true
[[ -s "$OUT/gitleaks.json" ]] || echo '[]' > "$OUT/gitleaks.json"
summarize gitleaks "$OUT/gitleaks.json" "gitleaks (git history)"
