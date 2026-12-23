#!/usr/bin/env bash
# Account live tests, one isolated instance per group; groups can run in parallel.
#   tests/live/accounts/run.sh core|recovery|passkey|timing [pytest args]
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../../.."  # repo root
group="${1:?group: core, recovery, passkey or timing}"
shift
files=(--file tests/stack/relaxed-limits.yml --file tests/stack/short-refresh.yml)
here=tests/live/accounts
case "$group" in
  core) tests=("$here/test_uniform_live.py" "$here/test_lockout_live.py" "$here/test_session_live.py"
               "$here/test_totp_live.py" "$here/test_passkey_browser_live.py") ;;
  recovery) tests=(tests/stack/test_realm_recovery_live.py tests/stack/test_realm_sessions_live.py
                   tests/stack/test_realm_settings_live.py) ;;
  passkey) tests=(tests/stack/test_mfa_live.py) ;;
  timing) tests=("$here/test_timing_live.py") ;;
  *) echo "unknown group: $group" >&2; exit 2 ;;
esac
exec tests/stack/stack.sh run --label "acct-$group" "${files[@]}" -- tests/stack/run-live.sh "${tests[@]}" -v -rxs "$@"
