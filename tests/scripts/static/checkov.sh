#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# checkov (frameworks: dockerfile, docker_compose via yaml/secrets) over api/Dockerfile, web/Dockerfile, docker-compose*.yml. Config: .checkov.yaml.
# Exit 0 clean, 1 failed checks, 2 tool/config error. Skips live ONLY in .checkov.yaml (each: reason + expires; enforced below).
# Image is pinned here (lib.sh is shared); bump: `docker buildx imagetools inspect bridgecrew/checkov:latest`.
CHECKOV_IMG="bridgecrew/checkov@sha256:acd111fb24e3d81856817aa2fbd113f39f0d40fcc895fb7670e5421731a053bc"  # resolved 2026-12-21 from :latest
python3 -I - "$ROOT/.checkov.yaml" <<'PY' || exit 2
import re, sys, datetime
bad = 0
for n, line in enumerate(open(sys.argv[1]), 1):
    m = re.match(r"\s*-\s*(CKV\w+)\s*(#.*)?$", line)
    if not m: continue
    c = m.group(2) or ""
    e = re.search(r"reason:.+expires:\s*(\d{4}-\d{2}-\d{2})", c)
    if not e: print(f".checkov.yaml:{n}: {m.group(1)} lacks 'reason:' + 'expires: YYYY-MM-DD'", file=sys.stderr); bad = 1
    elif e.group(1) < datetime.date.today().isoformat(): print(f".checkov.yaml:{n}: {m.group(1)} EXPIRED {e.group(1)}", file=sys.stderr); bad = 1
sys.exit(bad)
PY
mkdir -p "$OUT/checkov"; rm -f "$OUT/checkov/"*
files=(api/Dockerfile web/Dockerfile); for f in docker-compose*.yml; do files+=("$f"); done
args=(); for f in "${files[@]}"; do args+=(-f "/src/$f"); done
rc=0
docker run --rm -v "$ROOT:/src:ro" -v "$OUT/checkov:/out" "$CHECKOV_IMG" --config-file /src/.checkov.yaml "${args[@]}" \
  --framework dockerfile --framework secrets \
  -o json --output-file-path /out >"$OUT/checkov/stdout.txt" 2>&1 || rc=$?
# checkov: 0 pass, 1 failed checks, other = error
[[ $rc -le 1 ]] || { cat "$OUT/checkov/stdout.txt" >&2; exit 2; }
[[ -f "$OUT/checkov/results_json.json" ]] || { echo "checkov produced no results" >&2; cat "$OUT/checkov/stdout.txt" >&2; exit 2; }
python3 -I - "$OUT/checkov/results_json.json" <<'PY'
import json, sys
try:
    d = json.load(open(sys.argv[1])); d = d if isinstance(d, list) else [d]
    ran = sum(r["summary"]["passed"] + r["summary"]["failed"] for r in d if "results" in r)
    broken = sum(r["summary"]["parsing_errors"] for r in d if "results" in r)
except Exception as e:
    print(f"checkov report unreadable: {type(e).__name__}", file=sys.stderr); sys.exit(2)
if not ran or broken:
    print(f"checkov ran {ran} checks with {broken} parsing errors: not a complete scan", file=sys.stderr); sys.exit(2)
fails = [(r["check_type"], c) for r in d for c in r.get("results", {}).get("failed_checks", [])]
passed = sum(r.get("summary", {}).get("passed", 0) for r in d)
print(f"### checkov: {passed} passed, {len(fails)} failed\n")
if fails:
    print("| check | file:lines | resource | guideline |\n|---|---|---|---|")
    for _, c in fails: print(f"| {c['check_id']} {c['check_name']} | {c['file_path']}:{c['file_line_range'][0]}-{c['file_line_range'][1]} | {c['resource']} | {c.get('guideline') or ''} |")
sys.exit(1 if fails else 0)
PY
