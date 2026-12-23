#!/usr/bin/env bash
# Enforce: every non-comment line in an ignore file must carry a reason and an expiry: `CVE-X  # reason: ... expires: YYYY-MM-DD`.
# Fails on a missing reason/expiry or an expired entry. Usage: check-ignores.sh <file>
f="${1:?file}"; [[ -f "$f" ]] || exit 0
today=$(date +%F); bad=0
while IFS= read -r line; do
  [[ -z "${line// }" || "$line" =~ ^[[:space:]]*# ]] && continue
  if [[ ! "$line" =~ \#.*reason:.+expires:[[:space:]]*([0-9]{4}-[0-9]{2}-[0-9]{2}) ]]; then echo "ignore entry lacks 'reason:' + 'expires: YYYY-MM-DD': $line" >&2; bad=1
  elif [[ "${BASH_REMATCH[1]}" < "$today" ]]; then echo "ignore entry EXPIRED (${BASH_REMATCH[1]}): $line" >&2; bad=1; fi
done < "$f"
exit $bad
