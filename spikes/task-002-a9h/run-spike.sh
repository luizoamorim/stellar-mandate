#!/bin/sh
# Reproduz o spike TASK-002 Fase 1C e regrava results.txt (somente evidências).
set -e
cd "$(dirname "$0")"
cargo test --locked --lib -- --nocapture --test-threads=1 2>&1 \
  | sed -E 's/^test spike::[a-z0-9_]+ \.\.\. //' \
  | grep -E '^(ROW|EVID|COST|CALL|TREE)|^test result|^warning' > results.txt
cat results.txt | grep -E '^test result'
