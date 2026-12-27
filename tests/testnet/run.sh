#!/usr/bin/env bash
# Offline test suite for TASK-007 infrastructure. No network, no keys, no
# global configuration. Requires python3 >= 3.9 only. Mac (bash 3.2) and Linux.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONDONTWRITEBYTECODE=1
cd "$here"
exec python3 -B -m unittest discover -s "$here" -p 'test_*.py' "$@"
