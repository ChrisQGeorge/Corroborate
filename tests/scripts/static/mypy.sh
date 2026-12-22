#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# mypy --strict (+ pydantic plugin) on api/app; config in api/pyproject.toml. mypy over pyright: it is the checker the pydantic plugin targets
# (pydantic.mypy catches untyped/extra-allowing models, AIR-20) and pyright has no equivalent plugin; pyright's edge (speed, inference) is unneeded on ~150 lines.
# Installs api/requirements.txt so fastapi/starlette/pydantic types resolve. The pin lives here rather than in lib.sh.
MYPY_VER="2.5.0"
docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c \
  "pip install -q --no-cache-dir --root-user-action=ignore mypy==$MYPY_VER -r /src/requirements.txt >/dev/null 2>&1 && cd /src && mypy --output json --cache-dir /tmp/mypy-cache" > "$OUT/mypy.raw" || true
# mypy prints nothing in JSON mode when clean; distinguish that from an install failure by probing the tool separately
if [[ ! -s "$OUT/mypy.raw" ]]; then
  docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c "pip install -q --no-cache-dir --root-user-action=ignore mypy==$MYPY_VER >/dev/null 2>&1 && mypy --version" >/dev/null 2>&1 \
    || { echo "mypy could not be installed/run" >&2; exit 2; }
fi
: > "$OUT/mypy.json.tmp"; rm -f "$OUT/mypy.json.tmp"
python3 -I "$STATIC_DIR/lint-normalize.py" mypy "$OUT/mypy.raw" "$OUT/mypy.json" || { echo "mypy output unreadable" >&2; exit 2; }
summarize mypy "$OUT/mypy.json" "mypy --strict (api/app)"
