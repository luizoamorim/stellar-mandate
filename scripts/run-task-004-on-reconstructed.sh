#!/usr/bin/env bash
# TASK-005 R1 (review condition "complete the reproduction"): rebuilds the
# TASK-004 tree from the current one with
#   patch -R -E -p1 evidence/task-005-r1/task004-to-task005.diff
# checks it against evidence/task-004-r1/sources.sha256, and runs the COMPLETE
# scripts/build-and-test-task-004.sh inside that reconstructed tree (new build
# root, its own targets, offline). Every result file must be byte-identical to
# the official TASK-004 R1 evidence (evidence/task-004-r1).
# R3 (review R2 §5.1): the reconstructed tree is NOT a Git checkout of any
# commit. The TASK-004 script runs with Git confined to that tree (inherited
# GIT_DIR/GIT_WORK_TREE removed, GIT_CEILING_DIRECTORIES = build root), so its
# versions.txt carries empty commit_base/branch instead of another tree's
# commit; tree-identity.txt identifies the reconstruction by content. The inner
# commands.txt is sanitized with the same markers as the logs.
# Output: evidence/task-005-r1/task004-reconstructed/.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
OUT="evidence/task-005-r1/task004-reconstructed"
# shellcheck source=lib/evidence.sh
. scripts/lib/evidence.sh
mkdir -p "$OUT"
ev_init
new_run_root task004rec
COPY="$RUN/tree"
mkdir -p "$COPY"
[ -s evidence/task-005-r1/task004-to-task005.diff ] || fail "evidence/task-005-r1/task004-to-task005.diff ausente"
tar --exclude=target --exclude=test_snapshots -cf - Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts | tar -xf - -C "$COPY"
( cd "$COPY" && patch -R -E -p1 -s < "$REPO/evidence/task-005-r1/task004-to-task005.diff" ) || fail "patch -R falhou"
( cd "$COPY" && shasum -a 256 -c "$REPO/evidence/task-004-r1/sources.sha256" ) > "$OUT/sources.check" 2>&1 || fail "árvore TASK-004 não reconstrói"
pass "árvore TASK-004 reconstruída: $(grep -c ': OK$' "$OUT/sources.check") arquivos = evidence/task-004-r1/sources.sha256"
# Inputs the TASK-004 script reads (frozen or historical, never rewritten).
mkdir -p "$COPY/evidence" "$COPY/dist/mandate-interfaces" "$COPY/reference" "$COPY/evidence/task-002-remediation" "$COPY/evidence/task-004"
tar --exclude=target --exclude=test_snapshots -cf - reference/task-002-native | tar -xf - -C "$COPY"
cp -R evidence/historical "$COPY/evidence/"
cp -R evidence/task-004/wasm "$COPY/evidence/task-004/"
cp evidence/task-002-remediation/results.txt "$COPY/evidence/task-002-remediation/"
cp -R dist/mandate-interfaces/v1 "$COPY/dist/mandate-interfaces/"
{
  echo "tree_source=reconstructed-task-004-sources (patch -R -E -p1 evidence/task-005-r1/task004-to-task005.diff; not a Git checkout)"
  echo "task004_sources_sha256_digest=$(shasum -a 256 evidence/task-004-r1/sources.sha256 | cut -d' ' -f1)"
  echo "task004_to_task005_diff_sha256=$(shasum -a 256 evidence/task-005-r1/task004-to-task005.diff | cut -d' ' -f1)"
  echo "inner_git=confined (GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/GIT_COMMON_DIR unset; GIT_CEILING_DIRECTORIES=<build root>)"
  echo "inner_versions_commit_base=empty by design (no commit is attributed to the reconstructed tree)"
  tree_identity | sed 's/^/outer_/'
} > "$OUT/tree-identity.txt"
record_cmd "$(printf '%s | %s | %s' task004-script "${COPY#"$REPO"/}" "env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR GIT_CEILING_DIRECTORIES=<build root> bash scripts/build-and-test-task-004.sh")"
if ( cd "$COPY" && env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR GIT_CEILING_DIRECTORIES="$RUN" \
     bash scripts/build-and-test-task-004.sh ) > "$OUT/logs/task004-script.log" 2>&1; then
  pass "scripts/build-and-test-task-004.sh completo na árvore reconstruída: saída 0"
else
  st=$?; sanitize "$OUT/logs/task004-script.log"; cp -R "$COPY/evidence/task-004-r1" "$OUT/evidence" 2>/dev/null || true
  fail "script da TASK-004 falhou na árvore reconstruída (status $st); ver $OUT/logs/task004-script.log"
fi
sanitize "$OUT/logs/task004-script.log"
rm -rf "$OUT/evidence"; cp -R "$COPY/evidence/task-004-r1" "$OUT/evidence"
# The TASK-004 evidence.sh records commands unsanitized: same markers here
# (the reconstructed tree is the inner <repo>).
sed -e "s#$COPY#<repo>#g" "$OUT/evidence/commands.txt" > "$OUT/evidence/commands.txt.tmp" && mv "$OUT/evidence/commands.txt.tmp" "$OUT/evidence/commands.txt"
sanitize "$OUT/evidence/commands.txt"
grep -q '^commit_base=$' "$OUT/evidence/versions.txt" || fail "versions.txt interno atribui um commit à árvore reconstruída"
pass "árvore reconstruída sem commit atribuído (versions.txt interno: commit_base vazio; ver tree-identity.txt)"
for f in artifacts.txt results-native.txt results-wasm.txt abi.txt generated-clients.txt costs.txt task002-ported-results.txt task002-ported-vs-reference.diff sources.sha256; do
  same_file "$OUT/evidence/$f" "evidence/task-004-r1/$f" "reconstruída: $f idêntico ao oficial da TASK-004 R1"
done
grep -E '^PASS: .*(passed|paridade|pacote v1)' "$OUT/evidence/summary.txt" > "$OUT/inner-summary.txt" || fail "resumo interno vazio"
echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
