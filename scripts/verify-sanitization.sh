#!/usr/bin/env bash
# TASK-005 R3: offline check of the correspondence between the private
# originals and the sanitized files of this tree.
#
# Usage: scripts/verify-sanitization.sh <private-dir>
#   <private-dir> holds originals/<repository-path> and rules.json. It is kept
#   outside any repository and is never distributed.
#
# For every line of integration-tests/expected/sanitization-r3.map:
#   1. originals/<path> has the ORIGINAL SHA-256 of the map;
#   2. scripts/lib/sanitize_apply.py with rules.json turns it into a file with
#      the SANITIZED SHA-256 of the map;
#   3. <path> in this tree has that same SANITIZED SHA-256.
# rules.json must have the SHA-256 recorded in the map header. Nothing is
# written to the tree; no content of the originals is printed.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
[ $# -eq 1 ] && [ -d "$1/originals" ] && [ -f "$1/rules.json" ] || { echo "uso: $0 <diretório-privado com originals/ e rules.json>" >&2; exit 2; }
PRIV="$(cd "$1" && pwd)"
MAP=integration-tests/expected/sanitization-r3.map
want="$(sed -n 's/^# rules_sha256=\([0-9a-f]\{64\}\).*/\1/p' "$MAP")"
[ "$(shasum -a 256 "$PRIV/rules.json" | cut -d' ' -f1)" = "$want" ] || { echo "FAIL: rules.json difere do registrado no mapa" >&2; exit 1; }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
n=0; bad=0
while read -r orig san path; do
  case "$orig" in '#'*|'') continue ;; esac
  n=$((n + 1))
  if [ "$(shasum -a 256 "$PRIV/originals/$path" 2>/dev/null | cut -d' ' -f1)" != "$orig" ]; then
    echo "FAIL: original diverge do mapa: $path"; bad=$((bad + 1)); continue
  fi
  python3 -I scripts/lib/sanitize_apply.py "$PRIV/rules.json" "$PRIV/originals/$path" "$TMP/out" > /dev/null
  if [ "$(shasum -a 256 "$TMP/out" | cut -d' ' -f1)" != "$san" ]; then
    echo "FAIL: regras não reproduzem o sanitizado: $path"; bad=$((bad + 1)); continue
  fi
  if [ "$(shasum -a 256 "$path" 2>/dev/null | cut -d' ' -f1)" != "$san" ]; then
    echo "FAIL: arquivo da árvore diverge do sanitizado: $path"; bad=$((bad + 1)); continue
  fi
  echo "OK: $path"
done < "$MAP"
[ "$bad" -eq 0 ] && [ "$n" -gt 0 ] || { echo "FAIL: $bad de $n correspondências"; exit 1; }
echo "OK: $n de $n arquivos sanitizados correspondem aos originais privados (regras $want)"
