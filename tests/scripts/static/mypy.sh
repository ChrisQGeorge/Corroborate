#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# mypy --strict (+ pydantic plugin) on api/app; config in api/pyproject.toml. mypy over pyright: it is the checker the pydantic plugin targets
# (pydantic.mypy catches untyped/extra-allowing models, AIR-20) and pyright has no equivalent plugin; pyright's edge (speed, inference) is unneeded on ~150 lines.
# Installs api/requirements.txt so fastapi/starlette/pydantic types resolve. The pin lives here rather than in lib.sh.
MYPY_VER="2.5.0"
docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c \
  "pip install -q --no-cache-dir --root-user-action=ignore mypy==$MYPY_VER -r /src/requirements.txt >/dev/null 2>&1 || exit 90; cd /src && mypy --output json --cache-dir /tmp/mypy-cache" > "$OUT/mypy.raw" || rc=$?
# mypy: 0 clean (prints nothing in JSON mode), 1 findings; 2 is a mypy error and 90 a failed install
[[ ${rc:-0} -le 1 ]] || { echo "mypy could not be installed/run (rc=$rc)" >&2; head -c 2000 "$OUT/mypy.raw" >&2; exit 2; }
[[ ${rc:-0} == 0 ]] || grep -q '^{' "$OUT/mypy.raw" || { echo "mypy failed without a finding" >&2; exit 2; }
python3 -I "$STATIC_DIR/lint-normalize.py" mypy "$OUT/mypy.raw" "$OUT/mypy.json" || { echo "mypy output unreadable" >&2; exit 2; }
summarize mypy "$OUT/mypy.json" "mypy --strict (api/app)"
