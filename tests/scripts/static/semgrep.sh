#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# semgrep SAST: registry packs (need network) + our custom AI-failure-mode rules (.semgrep/ai-patterns.yml, AIR-NN in docs/design/08-ai-code-risks.md).
# Targets: api/app, web/src, compose files, Dockerfiles, shell scripts. Ignore: .semgrepignore. Rule fixtures are tested by semgrep-test.sh.
# SEMGREP_RULES overrides the registry packs (the local rules always run).
packs="${SEMGREP_RULES:-p/python p/typescript p/react p/secrets p/owasp-top-ten p/security-audit}"
rules=(--config .semgrep/ai-patterns.yml); for r in $packs; do rules+=(--config "$r"); done
targets=(); for t in api/app api/Dockerfile web/src web/Dockerfile docker-compose*.yml; do [[ -e $t ]] && targets+=("$t"); done
docker run --rm -v "$ROOT:/src:ro" -w /src "$SEMGREP_IMG" semgrep scan "${rules[@]}" --json --quiet --metrics=off \
  --exclude node_modules --exclude dist "${targets[@]}" > "$OUT/semgrep.json" || rc=$?
# semgrep: 0 ran (1 with findings); 2+ is a fatal error, e.g. a rule pack that did not load
[[ ${rc:-0} -le 1 && -s "$OUT/semgrep.json" ]] || { echo "semgrep failed (rc=${rc:-0})" >&2; head -c 2000 "$OUT/semgrep.json" >&2; exit 2; }
summarize semgrep "$OUT/semgrep.json" "semgrep (api/app, web/src, compose, Dockerfiles)"
