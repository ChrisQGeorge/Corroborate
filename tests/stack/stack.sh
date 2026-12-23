#!/usr/bin/env bash
# Isolated live-test stacks. See tests/stack/README.md.
#   tests/stack/stack.sh up [--label NAME]      prints the instance env file on stdout
#   tests/stack/stack.sh down NAME|ENV_FILE
#   tests/stack/stack.sh list
#   tests/stack/stack.sh run [--label NAME] -- CMD...    up, run CMD with the instance environment, down
set -euo pipefail
exec python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/stacklib.py" "$@"
