#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# bandit SAST on api/app (Python). Severity maps straight from bandit's LOW/MEDIUM/HIGH.
docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c \
  "pip install -q --no-cache-dir --root-user-action=ignore bandit==$BANDIT_VER >/dev/null 2>&1 && cd /src && bandit -r app -f json -q" > "$OUT/bandit.json" || rc=$?
# bandit: 0 clean, 1 findings; anything else (install failure included) is a tool error
[[ ${rc:-0} -le 1 && -s "$OUT/bandit.json" ]] || { echo "bandit failed (rc=${rc:-0})" >&2; exit 2; }
summarize bandit "$OUT/bandit.json" "bandit (api/app)"
