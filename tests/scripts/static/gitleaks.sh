#!/usr/bin/env bash
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"; need_docker; cd "$ROOT"
# gitleaks over the full history of the checked-out commit (config: .gitleaks.toml). In CI the checkout needs fetch-depth: 0.
# Exit 0 clean, 1 findings, 2 tool error: a failed, empty, unreadable or commit-less scan is never reported as clean.
die() { echo "gitleaks: $*" >&2; exit 2; }
# In a linked worktree $ROOT/.git is a file that points outside $ROOT, so mount the shared git directory, not the tree.
common="$(git -C "$ROOT" rev-parse --git-common-dir)" || die "not a git repository: $ROOT"
GITDIR="$(cd "$ROOT" && cd "$common" && pwd)" || die "no git directory: $common"
head="$(git -C "$ROOT" rev-parse --verify -q 'HEAD^{commit}')" || die "no commit checked out"
shallow="$(git -C "$ROOT" rev-parse --is-shallow-repository)" || die "cannot read the repository"
[[ "$shallow" == false ]] || die "shallow clone: history is incomplete (fetch-depth: 0)"
[[ -s "$ROOT/.gitleaks.toml" ]] || die "missing .gitleaks.toml"
report="$OUT/gitleaks.json"; err="$OUT/gitleaks.err"; rm -f "$report" "$err" "$OUT/gitleaks.md"
rc=0
docker run --rm --network none -v "$GITDIR:/repo:ro" -v "$ROOT/.gitleaks.toml:/gitleaks.toml:ro" "$GITLEAKS_IMG" \
  git /repo --config /gitleaks.toml --log-opts="--full-history --diff-merges=separate $head" \
  --redact --report-format json --report-path - --no-banner --no-color --exit-code 10 >"$report" 2>"$err" || rc=$?
fail() { cat "$err" >&2; die "$@"; }
[[ $rc == 0 || $rc == 10 ]] || fail "scan failed (exit $rc)"
if grep -q ' ERR ' "$err"; then fail "the scanner logged an error"; fi
grep -Eq '(^|[^0-9])[1-9][0-9]* commits scanned' "$err" || fail "no commits were scanned"
[[ -s "$report" ]] || fail "no report was written"
src=0; summarize gitleaks "$report" "gitleaks (git history)" || src=$?
[[ $src -le 1 ]] || die "unreadable report"
# the exit code and the report must agree
[[ $((rc == 10)) == "$src" ]] || die "exit code $rc does not match the report"
exit $src
