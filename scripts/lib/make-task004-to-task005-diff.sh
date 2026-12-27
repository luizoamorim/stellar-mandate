#!/usr/bin/env bash
# Writes evidence/task-005-r1/task004-to-task005.diff: the complete change from
# the TASK-004 sources (as recorded in evidence/task-004-r1/sources.sha256) to
# the current tree, for `patch -p1` (and `patch -R -p1` to go back).
# Usage: scripts/lib/make-task004-to-task005-diff.sh <dir-with-the-TASK-004-sources>
set -euo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OLD="$(cd "$1" && pwd)"
( cd "$OLD" && shasum -a 256 -c "$REPO/evidence/task-004-r1/sources.sha256" > /dev/null ) || { echo "fonte TASK-004 não confere com evidence/task-004-r1/sources.sha256" >&2; exit 1; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/a" "$TMP/b"
( cd "$OLD" && find Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts -type f ! -path '*/target/*' ! -path '*/test_snapshots/*' | tar -cf - -T - ) | tar -xf - -C "$TMP/a"
( cd "$REPO" && find Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts -type f ! -path '*/target/*' ! -path '*/test_snapshots/*' ! -path 'scripts/reproduce-task-002.sh' | tar -cf - -T - ) | tar -xf - -C "$TMP/b"
# reproduce-task-002.sh is not part of the TASK-004 build sources; keep the old copy on both sides.
[ -f "$TMP/a/scripts/reproduce-task-002.sh" ] && cp "$TMP/a/scripts/reproduce-task-002.sh" "$TMP/b/scripts/reproduce-task-002.sh"
mkdir -p "$REPO/evidence/task-005-r1"
st=0; ( cd "$TMP" && diff -ruN a b ) > "$REPO/evidence/task-005-r1/task004-to-task005.diff" || st=$?
[ "$st" -le 1 ] || { echo "diff falhou ($st)" >&2; exit 1; }
echo "evidence/task-005-r1/task004-to-task005.diff: $(grep -c '^diff -ruN' "$REPO/evidence/task-005-r1/task004-to-task005.diff") arquivos"
