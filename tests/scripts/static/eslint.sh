#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# ESLint (typescript-eslint recommended-type-checked + security + react XSS rules + no-unsanitized) on web/src. Usage: eslint.sh
# Toolchain is web/lint/package-lock.json (npm ci, exact pins): separate from web/package.json because typescript-eslint needs the
# typescript JS API (<6.1) and the app builds with TypeScript 7. Runs in the node base web/Dockerfile uses; web/ is mounted read-only.
NODE_IMG="$(grep -m1 '^FROM node' web/Dockerfile | awk '{print $2}')"
rc=0
docker run --rm -v "$ROOT/web:/src:ro" "$NODE_IMG" sh -c '
  set -e
  mkdir -p /tmp/w && cd /src && tar cf - --exclude=node_modules --exclude=dist . | tar xf - -C /tmp/w
  cd /tmp/w/lint && npm ci --ignore-scripts --no-audit --no-fund >&2
  ln -s /tmp/w/lint/node_modules /tmp/w/node_modules
  cd /tmp/w && ./node_modules/.bin/eslint -f json . 2>/tmp/eslint.err || rc=$?
  [ "${rc:-0}" -le 1 ] || { cat /tmp/eslint.err >&2; exit 2; }
  exit "${rc:-0}"
' > "$OUT/eslint.raw" || rc=$?
[[ $rc -le 1 && -s "$OUT/eslint.raw" ]] || { echo "eslint tool error (rc=$rc)" >&2; head -c 2000 "$OUT/eslint.raw" >&2; exit 2; }
# strip any npm noise before the JSON array
python3 -I -c 'import sys; t=open(sys.argv[1]).read(); open(sys.argv[2],"w").write(t[t.index("["):])' "$OUT/eslint.raw" "$OUT/eslint.arr" || { echo "eslint output not JSON" >&2; exit 2; }
# no linted file, or exit 1 without a single message, means eslint did not do its job
python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d and (sys.argv[2]=="0" or any(f["messages"] for f in d)) else 1)' "$OUT/eslint.arr" "$rc" \
  || { echo "eslint linted nothing or failed without a finding (rc=$rc)" >&2; exit 2; }
python3 -I "$STATIC_DIR/lint-normalize.py" eslint "$OUT/eslint.arr" "$OUT/eslint.json" || { echo "eslint output unreadable" >&2; exit 2; }
summarize eslint "$OUT/eslint.json" "eslint (web/src)"
