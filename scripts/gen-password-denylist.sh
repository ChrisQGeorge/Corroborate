#!/usr/bin/env bash
# Regenerates keycloak/password-blacklists/common-passwords.txt, the list behind the realm's passwordBlacklist policy.
# Source: SecLists (MIT licence, notice beside the list) at a pinned commit, verified by sha256.
# Kept: lower-cased entries of 12 or more printable characters (shorter ones already fail the length rule).
# EXCLUDE_PATTERNS=<file> drops entries matching any regular expression in that file (one per line, "cs:" prefix =
# case-sensitive); the number dropped is printed.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
COMMIT=0aa4d39c6516e68840ed1c0a10a763d2710a7c1d
URL="https://raw.githubusercontent.com/danielmiessler/SecLists/$COMMIT/Passwords/Common-Credentials/xato-net-10-million-passwords-1000000.txt"
SHA256=424a3e03a17df0a2bc2b3ca749d81b04e79d59cb7aeec8876a5a3f308d0caf51
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
curl -fsSL --proto '=https' -o "$tmp/source.txt" "$URL"
echo "$SHA256  $tmp/source.txt" | sha256sum -c --quiet -
python3 -I - "$tmp/source.txt" keycloak/password-blacklists/common-passwords.txt "${EXCLUDE_PATTERNS:-}" <<'PY'
import re
import sys

source, target, exclude = sys.argv[1:]
rules = []
if exclude:
    for line in open(exclude, encoding="utf-8"):
        line = line.strip()
        if line and not line.startswith("#"):
            cs = line.startswith("cs:")
            rules.append(re.compile(line[3:] if cs else line, 0 if cs else re.I))
with open(source, encoding="utf-8", errors="replace") as f:
    words = {line.rstrip("\r\n").lower() for line in f}
kept = sorted(w for w in words if len(w) >= 12 and w.isprintable() and "\ufffd" not in w)
dropped = [w for w in kept if any(r.search(w) for r in rules)]
kept = [w for w in kept if w not in set(dropped)]
with open(target, "w", encoding="utf-8", newline="\n") as f:
    f.write("".join(w + "\n" for w in kept))
print(f"{len(kept)} entries written, {len(dropped)} dropped by exclusion patterns")
PY
