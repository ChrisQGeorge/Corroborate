#!/usr/bin/env bash
# Run every static scanner and AI-code lint gate (or a chosen few). Usage: run-all.sh [--only <tool>[,<tool>]] [--fail-on LOW|MEDIUM|HIGH|CRITICAL] [--no-build]
# tools: pip-audit osv-scanner npm-audit trivy-images hadolint bandit semgrep gitleaks | ruff mypy eslint semgrep-test deps-exist caddy compose oauth2-proxy keycloak checkov trivy-config pytest-guards
# Exit: 0 clean at threshold, 1 findings >= threshold in any tool, 2 a tool errored (a tool error is never reported as clean).
# Summary: appended to $GITHUB_STEP_SUMMARY when set, always printed; full JSON/markdown in $STATIC_OUT (default /tmp/corroborate-static).
set -uo pipefail
D="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ALL=(pip-audit osv-scanner npm-audit trivy-images hadolint bandit semgrep gitleaks
     ruff mypy eslint semgrep-test deps-exist caddy compose oauth2-proxy keycloak checkov trivy-config pytest-guards)
only=(); extra=()
while [[ $# -gt 0 ]]; do case $1 in
  --only) IFS=, read -ra only <<<"$2"; shift 2;;
  --fail-on) export FAIL_ON="$2"; shift 2;;
  --no-build) extra+=(--no-build); shift;;
  -h|--help) sed -n 2,6p "$0"; exit 0;;
  *) echo "unknown arg $1" >&2; exit 2;; esac; done
[[ ${#only[@]} -gt 0 ]] || only=("${ALL[@]}")
worst=0; declare -A res
for t in "${only[@]}"; do
  [[ -x "$D/$t.sh" ]] || { echo "unknown tool: $t (have: ${ALL[*]})" >&2; exit 2; }
  a=(); [[ $t == trivy-images ]] && a=("${extra[@]}")
  "$D/$t.sh" "${a[@]}"; rc=$?; res[$t]=$rc
  (( rc > worst )) && worst=$rc
done
{ echo; echo "### Static scan result (fail-on ${FAIL_ON:-HIGH})"; echo; echo "| tool | result |"; echo "|---|---|"
  for t in "${only[@]}"; do case ${res[$t]} in 0) r="clean";; 1) r="FINDINGS";; *) r="TOOL ERROR";; esac; echo "| $t | $r |"; done; } | tee -a "${GITHUB_STEP_SUMMARY:-/dev/null}"
exit $worst
