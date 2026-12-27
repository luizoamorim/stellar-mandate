#!/usr/bin/env bash
# TASK-002: independent reproduction of the frozen native reference
# (reference/task-002-native/) — N-08, T20, F2-03 and TASK-004 review W-02/W-04/W-05.
#
# - New build root per run (scripts/lib/evidence.sh), subdirectories `ref` and
#   `spike`; offline; commands, test executables and tools hashed.
# - The results must be byte-identical to the frozen, reviewed results
#   (evidence/task-002-remediation/results.txt, SHA-256 1d34825a…).
# - The reviewed Phase 2 tree (41 files) is rebuilt in a scratch directory and
#   checked against evidence/task-002-remediation/reviewed-tree.sha256.
# - Previous evidence is never rewritten (hash-checked).
# - TASK-005 R3: files sanitized for distribution are accepted only with the
#   exact sanitized SHA-256 mapped from the pinned original
#   (integration-tests/expected/sanitization-r3.map, check_pinned); the tree is
#   identified by tree_identity (never by another tree's commit); the A0 base
#   comes from reference/base-97a9c6a (pinned), so no Git history is required.
# Output: evidence/task-002-r1/.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
CRATE="reference/task-002-native"
OUT="evidence/task-002-r1"
# shellcheck source=lib/evidence.sh
. scripts/lib/evidence.sh
mkdir -p "$OUT"
ev_init
new_run_root task002
record_tools

{
  tree_identity
  echo "rustc=$(rustc --version)"
  echo "cargo=$(cargo --version)"
  for p in soroban-sdk soroban-env-host stellar-tokens stellar-contract-utils; do
    echo "$p=$(grep -A1 "^name = \"$p\"$" "$CRATE/Cargo.lock" | sed -n 's/^version = "\(.*\)"/\1/p')"
  done
  echo "cargo_lock_sha256=$(shasum -a 256 "$CRATE/Cargo.lock" | cut -d' ' -f1)"
} > "$OUT/versions.txt"

# Effective sources and the frozen manifest.
find "$CRATE/Cargo.toml" "$CRATE/Cargo.lock" "$CRATE/src" -type f | LC_ALL=C sort | xargs shasum -a 256 > "$OUT/sources.sha256"
A0_BASE="reference/base-97a9c6a/src/lib.rs"
shasum -a 256 scripts/reproduce-task-002.sh scripts/lib/evidence.sh "$A0_BASE" "$SANITIZATION_MAP" >> "$OUT/sources.sha256"
check_pinned "$CRATE/MANIFEST.sha256" "$CRATE" "$CRATE/" "$OUT/manifest.r3.sha256" "$OUT/manifest.check" \
  || fail "reference/task-002-native difere do MANIFEST.sha256; ver $OUT/manifest.check"
pass "referência congelada confere com MANIFEST.sha256 ($(wc -l < "$CRATE/MANIFEST.sha256" | tr -d ' ') arquivos; $PINNED_TRANSLATED sanitizado(s) pelo mapa R3)"

# Preserved evidence: Phase 2, its remediation (as reviewed) and historical files.
cat > "$OUT/preserved.expected" <<'EOF'
9a069aeb0c9a2b2e8678f270098442022c18b924081509cd79ea51dbe0292815  reference/task-002-native/Cargo.lock
8f2618e60faf0d7f5302ebdd3a1aa9a669444c53a886d482cfe307d363004bdf  reference/task-002-native/MANIFEST.sha256
2c5da1a134381ace386d5591f674126c570e932ffd2603baada622567e9d8b7d  results.txt
e2eaec41b628e1d85d43cddba3e869a7cbc9a5103172bd710c2b67a478fe3769  docs/TASK-002-DESIGN.md
8b9812df3fa5187105fb79d8f3126cc4df42d4f7dea81c387b3b4e1d53bdd6f8  docs/TASK-002-DESIGN-ADDENDUM.md
6ef4af146f9628c1072da910b493c5279c719863a3face4ce8ec9286b917b387  docs/TASK-002-SPIKE-REPORT.md
b53c872315f5adf24ae5e7cf8db4cadd79c0749a19731a2f7fff9e7b6450657d  docs/TASK-002-PHASE2-REPORT.md
9724e37e8f04ad2820f97ddf18f091dc2ae35d57eb8c8f95873b7e39bc6704fc  spikes/task-002-a9h/Cargo.lock
8e244dc85ee57cfb0dc463b0c46406652ff68d1b7dffeae3dd8a558e0186eef0  spikes/task-002-a9h/Cargo.toml
1fb9346a7dd42bd8e7e286ac390f119649aee5b96bac6ce90bfbb7d74f4dfe5f  spikes/task-002-a9h/README.md
1a4785ac42f0d2c6170993506a350532b77486abda249af6a53c2c0d2397cb6e  spikes/task-002-a9h/results.txt
d73460ee9b428c05244653f49f1c245805d17052fdc0e6bf975245c851ef3ed2  spikes/task-002-a9h/run-spike.sh
b0ae08f63716c4db7ad3a45abb46fc693556e6c131a58c1364dfd8990d3f39ac  spikes/task-002-a9h/src/lib.rs
01b09beeac37db337c69e0979b0c0f4f639a713de504401fc63bbc15e2c1fe8b  spikes/task-002-a9h/src/spike.rs
10cd18c6e6409e1c8bca14fdf208826557f119b428d405927075e9d91dea355e  evidence/task-002-phase2/a0-vs-97a9c6a.diff
82a5228a762b52e5c58b72bb5195719f65bdc65415bbb73b3849cd2000cb1605  evidence/task-002-phase2/n08-check.txt
39bbbdc9b4dec835e85c9356ba3504a0f606e67a721586087f14abc520e139d7  evidence/task-002-phase2/preserved.check
cb1c2c0a8981e3e6b4460180f8341c5eaafc76ff1703f39a0763ee003e5b2e85  evidence/task-002-phase2/preserved.expected
59a6d14aaa54167b3072aa387b2da886da0e5926202948de492b9a7a94607380  evidence/task-002-phase2/results.txt
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  evidence/task-002-phase2/spike-diff.txt
b577a19e728b43073c642df78413170ecb706f070af1445d7a737278a0e432c2  evidence/task-002-phase2/spike-rerun-results.txt
a521b7669a5e12d604d419a846d03979e2099277bb694d74cefa43e822ad7f44  evidence/task-002-phase2/summary.txt
4007daa064c4354b92568c0d75ccf5b8b4ee003b295486193b10ed65b59c3ac4  evidence/task-002-phase2/versions.txt
1d34825a2e8a9822dea51d06371d0011798efc214f9b5a1d9599ea1c4ea3e44e  evidence/task-002-remediation/results.txt
cd59da41f9bd4b344ac939a6f9369cab3d9b5946b43eee546ae8f4fb30971040  evidence/task-002-remediation/remediation.diff
8315455ae65030e1beba1e6146449e23eb92e677aad3df743e38245a9bf19a4d  evidence/task-002-remediation/reviewed-tree.sha256
16f0cc48db5dcee26582f31062cddec25c34a8ab27364eadab80bcceee7b638a  evidence/task-002-remediation/f2-03-check.txt
130be4002f890916762516df67f83787c248fbedf2b1dd502e8820807b955a83  evidence/historical/task-002-phase2/README.md
de55c33f371bd242234e84c67e9b4d15f96e093b99c7e1efceea347799045737  evidence/historical/task-002-phase2/scripts/reproduce-task-002.sh
1925131454e6cb5a505394a6b552b3bc0202a8721346dc217d70277bdcf9435b  evidence/historical/task-004-reviewed/README.md
ab8ac898ce6b52b9b21e94f35ae6ceebac01c43289df288ca5f2176ad1ecb4b0  evidence/historical/task-004-reviewed/scripts/build-and-test-task-004.sh
ca35f99e84b91cf23232bdf991aa53e5ffbed705d95e70070e95fff1a40a3f99  evidence/historical/task-004-reviewed/scripts/reproduce-task-002.sh
EOF
check_pinned "$OUT/preserved.expected" . "" "$OUT/preserved.r3.sha256" "$OUT/preserved.check" \
  || fail "evidência preservada foi alterada; ver $OUT/preserved.check"
pass "evidências anteriores intactas ($(wc -l < "$OUT/preserved.expected" | tr -d ' ') arquivos; $PINNED_TRANSLATED sanitizado(s) pelo mapa R3)"

# W-04: the reviewed Phase 2 tree (41 files) rebuilds completely.
REB="$RUN/reviewed-tree"
mkdir -p "$REB/scripts" "$REB/evidence"
cp -R "$CRATE/src" "$REB/src"; cp "$CRATE/Cargo.toml" "$CRATE/Cargo.lock" "$REB/"
( cd "$REB" && patch -R -p1 -s < "$REPO/evidence/task-002-remediation/remediation.diff" ) || fail "patch -R da remediação falhou"
cp evidence/historical/task-002-phase2/README.md "$REB/README.md"
cp evidence/historical/task-002-phase2/scripts/reproduce-task-002.sh "$REB/scripts/"
cp -R results.txt docs spikes "$REB/"; cp -R evidence/task-002-phase2 "$REB/evidence/"
check_pinned evidence/task-002-remediation/reviewed-tree.sha256 "$REB" "" "$OUT/reviewed-tree.r3.sha256" "$OUT/reviewed-tree.check" \
  || fail "árvore revisada da Fase 2 não reconstrói; ver $OUT/reviewed-tree.check"
pass "árvore revisada da Fase 2: $(grep -c ': OK$' "$OUT/reviewed-tree.check") de 41 arquivos reconstruídos (33 diretos, 6 por patch -R, 2 históricos; $PINNED_TRANSLATED sanitizado(s) pelo mapa R3)"

# 1-5. Reference: build, suite, filters (dedicated, new target).
export CARGO_TARGET_DIR="$RUN/ref"
step build "$CRATE" cargo build --locked --lib
step suite "$CRATE" cargo test --locked --lib -- --test-threads=1
expect_count suite 51
step original16 "$CRATE" cargo test --locked --lib -- --test-threads=1 tests:: signed::
expect_count original16 16
step signed6 "$CRATE" cargo test --locked --lib signed:: -- --nocapture --test-threads=1
expect_count signed6 6
step phase2 "$CRATE" cargo test --locked --lib phase2:: -- --nocapture --test-threads=1
expect_count phase2 35
extract phase2 '^test phase2::[a-z0-9_:]+ \.\.\. ' '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT|RAW) ' "$OUT/results.txt"
families "$OUT/results.txt" ROW=140 REGR=13 COST=15 DELTA=3 EVID=14 DIFF=3 CALL=25 AUTH=1 EXPECT=1 RAW=5
required_ids "$OUT/results.txt" '[A-Za-z0-9+/-]+ *' SP-1 SP-2 SP-3a SP-3b SP-3c SP-4a SP-4b SP-4c SP-4d SP-4e SP-4f SP-4g SP-5 \
  SP-7 SP-8a SP-8b SP-9 T05/SP-4c T08 T09 T10 T11 T12 T13 T14 T15 T16 T17 T18 N-03 N-04 G6 C-POS C-PAIR C-AMT C-DIRECT
for r in R-1 R-2 R-3 R-4a R-4b R-5; do grep -qE "^REGR \| $r +\|" "$OUT/results.txt" || fail "REGR $r ausente"; done
same_file "$OUT/results.txt" evidence/task-002-remediation/results.txt "results.txt idêntico ao resultado revisado (1d34825a…)"

# 6. Historical spike (dedicated, new target).
export CARGO_TARGET_DIR="$RUN/spike"
step spike-rerun spikes/task-002-a9h cargo test --locked --lib -- --nocapture --test-threads=1
expect_count spike-rerun 16
extract spike-rerun '^test spike::[a-z0-9_]+ \.\.\. ' '^(ROW|EVID|COST|CALL|TREE)|^test result|^warning' "$OUT/spike-rerun-results.txt"
grep -v '^test result' "$OUT/spike-rerun-results.txt" > "$OUT/spike-rerun-normalized.txt" || fail "normalização do spike falhou"
grep -v '^test result' spikes/task-002-a9h/results.txt > "$OUT/.spike-hist.txt" || fail "normalização do histórico falhou"
st=0; diff "$OUT/.spike-hist.txt" "$OUT/spike-rerun-normalized.txt" > "$OUT/spike-diff.txt" || st=$?
rm -f "$OUT/.spike-hist.txt"
[ "$st" -eq 0 ] || fail "spike diverge do histórico ou diff falhou (status $st); ver $OUT/spike-diff.txt"
pass "spike reproduz results.txt histórico (normalizado sem a linha de duração)"

# 7. A0 baseline versus commit 97a9c6a. R3: the base is the pinned copy
# reference/base-97a9c6a/src/lib.rs (SHA-256 and Git blob id checked); when this
# tree is a Git checkout that contains 97a9c6a, the copy must equal the object.
[ "$(shasum -a 256 "$A0_BASE" | cut -d' ' -f1)" = 53314168a40d3dc38a5cc18e1557e2590563947fb755e6f4dd55dbb8e53d3ce2 ] \
  || fail "$A0_BASE difere do SHA-256 fixado"
[ "$(env -u GIT_DIR -u GIT_WORK_TREE git hash-object --no-filters "$A0_BASE")" = 85363a1f3dd63f85be16a8988218b8866f41504c ] \
  || fail "$A0_BASE difere do blob Git 97a9c6a:src/lib.rs"
if git_here cat-file -e 97a9c6a:src/lib.rs 2>/dev/null; then
  git_here show 97a9c6a:src/lib.rs | cmp -s - "$A0_BASE" || fail "$A0_BASE difere de 97a9c6a:src/lib.rs"
  pass "base A0: cópia fixada = objeto Git 97a9c6a:src/lib.rs"
else
  pass "base A0: árvore sem o objeto 97a9c6a; usada a cópia fixada (SHA-256 e blob id conferidos)"
fi
cp "$A0_BASE" "$OUT/.a0-full.rs"
sed -n '12,181p' "$OUT/.a0-full.rs" > "$OUT/.a0-97a9c6a.rs" || fail "sed do A0 falhou"
st=0
diff -u --label "97a9c6a:src/lib.rs (linhas 12-181)" --label "src/phase2/a0.rs" "$OUT/.a0-97a9c6a.rs" "$CRATE/src/phase2/a0.rs" > "$OUT/a0-vs-97a9c6a.diff" || st=$?
rm -f "$OUT/.a0-full.rs" "$OUT/.a0-97a9c6a.rs"
[ "$st" -le 1 ] || fail "diff do A0 falhou com status $st"
same_file "$OUT/a0-vs-97a9c6a.diff" evidence/task-002-phase2/a0-vs-97a9c6a.diff "diff A0 x 97a9c6a idêntico ao da Fase 2 (status $st, diferença esperada)"

# 8. Sources unchanged; results bound to the manifest.
shasum -a 256 -c "$OUT/sources.sha256" > "$OUT/sources.check" 2>&1 || fail "fontes mudaram durante a execução"
finalize_executables
{
  echo "sources_sha256_digest=$(shasum -a 256 "$OUT/sources.sha256" | cut -d' ' -f1)"
  echo "results_sha256=$(shasum -a 256 "$OUT/results.txt" | cut -d' ' -f1)"
  echo "spike_rerun_results_raw_sha256=$(shasum -a 256 "$OUT/spike-rerun-results.txt" | cut -d' ' -f1)"
  echo "spike_rerun_results_normalized_sha256=$(shasum -a 256 "$OUT/spike-rerun-normalized.txt" | cut -d' ' -f1)"
  echo "executables_sha256_digest=$(shasum -a 256 "$OUT/executables.sha256" | cut -d' ' -f1)"
  echo "tools_sha256_digest=$(shasum -a 256 "$OUT/tools.sha256" | cut -d' ' -f1)"
} > "$OUT/run-manifest.txt"
pass "resultados associados a sources.sha256, executables.sha256 e tools.sha256 (run-manifest.txt)"
echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
