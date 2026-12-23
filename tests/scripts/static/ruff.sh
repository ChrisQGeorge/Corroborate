#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# ruff (flake8-bandit S, B, BLE, T20, ASYNC, G, TRY, SIM, PL, RUF, PGH, ANN, E/F/I) on api/app; rules + ignores live in api/pyproject.toml.
# The pin lives here rather than in lib.sh; runs in the same pinned python base as bandit.sh.
RUFF_VER="0.17.8"
docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c \
  "pip install -q --no-cache-dir --root-user-action=ignore ruff==$RUFF_VER >/dev/null 2>&1 && cd /src && ruff check app --no-cache --output-format json" > "$OUT/ruff.raw" || rc=$?
# ruff: 0 clean, 1 findings; anything else (install failure included) is a tool error
[[ ${rc:-0} -le 1 && -s "$OUT/ruff.raw" ]] || { echo "ruff failed (rc=${rc:-0})" >&2; exit 2; }
[[ ${rc:-0} == 0 || "$(tr -d '[:space:]' < "$OUT/ruff.raw")" != "[]" ]] || { echo "ruff failed without a finding" >&2; exit 2; }
python3 -I "$STATIC_DIR/lint-normalize.py" ruff "$OUT/ruff.raw" "$OUT/ruff.json" || { echo "ruff output unreadable" >&2; exit 2; }
summarize ruff "$OUT/ruff.json" "ruff (api/app)"
