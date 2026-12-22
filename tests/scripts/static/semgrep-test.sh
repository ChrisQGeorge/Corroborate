#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# Runs `semgrep --test` over .semgrep/ (fixtures ai-patterns.{py,ts,tsx,test.yaml} annotated ruleid:/ok:) so custom rules cannot rot silently.
# Fails (exit 1) if any annotated line is missed or falsely matched. Offline: no registry access needed.
docker run --rm -v "$ROOT:/src:ro" -w /src/.semgrep "$SEMGREP_IMG" semgrep --test --metrics=off .
