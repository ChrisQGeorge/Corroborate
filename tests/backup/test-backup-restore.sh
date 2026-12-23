#!/usr/bin/env bash
# Real backup and restore between two throwaway instances (tests/stack/README.md). Arguments go to pytest.
# Needs docker, gpg 2.2 or later, and Python with venv.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."  # repo root
# The test creates and removes its own two instances; a set STACK_ENV stops run-live.sh from adding a third.
STACK_ENV="${STACK_ENV:-none}" exec tests/stack/run-live.sh tests/backup/test_backup_restore_live.py -v "$@"
