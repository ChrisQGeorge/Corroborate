#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# pip-audit on api/requirements.txt (PyPI advisories + fixed versions). Usage: pip-audit.sh   (env FAIL_ON=HIGH, STATIC_OUT=dir)
rc=0
docker run --rm -v "$ROOT/api:/src:ro" "$PY_IMG" sh -c \
  "pip install -q --no-cache-dir --root-user-action=ignore pip-audit==$PIP_AUDIT_VER >/dev/null 2>&1 && pip-audit -r /src/requirements.txt --no-deps --disable-pip -f json 2>/dev/null" \
  > "$OUT/pip-audit.json" || rc=$?
# pip-audit exits 1 when vulns found (JSON still valid); any other code, or no JSON, is a tool error
[[ $rc -le 1 && -s "$OUT/pip-audit.json" ]] || { echo "pip-audit failed (rc=$rc)" >&2; exit 2; }
summarize pip-audit "$OUT/pip-audit.json" "pip-audit (api/requirements.txt)"
