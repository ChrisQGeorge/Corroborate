#!/usr/bin/env bash
# AIR-01: hallucinated / slopsquatted dependency gate. Stdlib python in the pinned python image, network to PyPI/npm only.
# Off-the-shelf evaluation (docs/design/08-ai-code-risks.md): GuardDog needs per-package downloads and is a malware heuristic,
# not an existence check; osv-scanner (osv-scanner.sh) covers known-malicious names; npm audit signatures does not detect a fresh squat.
# So: this gate for existence/age/typosquat, those as backstops. Usage: deps-exist.sh [--strict] [extra deps_exist.py args]
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker
"$STATIC_DIR/check-ignores.sh" "$STATIC_DIR/deps-allowlist.txt" || exit 2
rc=0
docker run --rm -v "$ROOT:/src:ro" -v "$STATIC_DIR:/static:ro" "$PY_IMG" python -I /static/deps_exist.py --root /src --allowlist /static/deps-allowlist.txt "$@" | tee "$OUT/deps-exist.txt" || rc=${PIPESTATUS[0]}
if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then { echo "### deps-exist"; echo '```'; cat "$OUT/deps-exist.txt"; echo '```'; } >> "$GITHUB_STEP_SUMMARY"; fi
exit $rc
