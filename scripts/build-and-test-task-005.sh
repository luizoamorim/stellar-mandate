#!/usr/bin/env bash
# TASK-005: Gate events + independence between issuer-administered eligibility
# and delegated authorization. Build, interface package v2, native + Wasm
# suites, event validation, costs v1 vs v2. All local and offline.
#
# Same guarantees as build-and-test-task-004.sh (new build root per run, two
# Wasm builds in new targets, executables hashed, clean specs, exact counts),
# plus:
# - executor, rwa_token and demo_identity must be byte-identical to the v1
#   package (only the Gate changes in TASK-005);
# - the TASK-004 sources are rebuilt from the current tree with
#   `patch -R evidence/task-005-r1/task004-to-task005.diff`, checked against
#   evidence/task-004-r1/sources.sha256, and compiled again: the result must be
#   the v1 package Wasm byte for byte (TASK-004 and TASK-005 artifacts are
#   kept distinct and both reproducible);
# - the TASK-004 matrix (148 ROW per mode) must give the same results as in
#   evidence/task-004-r1;
# - the TASK-002 port may differ from the reference only by the pinned v2
#   diff (T18 lines + the cost of the events in A3+A9 and A9-H; attestation
#   deltas unchanged).
# R1 (review of 25/12/2026): output in evidence/task-005-r1/; the reviewed
# TASK-005 evidence and the APPROVED v2 package are checked against
# integration-tests/expected/preserved-task-005.sha256 and never rewritten
# (the v2 package is regenerated and must be identical); event schema,
# real-stream S5 and lab-indexer suites added; package READMEs hashed
# separately (they are outside SHA256SUMS by design).
# R3: the tree is identified by tree_identity (never by another tree's
# commit); a file sanitized for distribution is accepted in the preserved
# manifest only with the exact sanitized SHA-256 mapped from its pinned
# original (integration-tests/expected/sanitization-r3.map, check_pinned).
# Output: evidence/task-005-r1/.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
OUT="evidence/task-005-r1"
NAMES=(mandate_gate executor rwa_token demo_identity)
# shellcheck source=lib/evidence.sh
. scripts/lib/evidence.sh
mkdir -p "$OUT"
ev_init
new_run_root task005
record_tools

{
  tree_identity
  echo "rustc=$(rustc --version)"
  echo "rustc_host=$(rustc -vV | sed -n 's/^host: //p')"
  echo "cargo=$(cargo --version)"
  echo "stellar_cli=$(stellar --version | head -1)"
  echo "wasm_target=$(rustup target list --installed | grep -x wasm32v1-none)"
  for p in soroban-sdk soroban-env-host stellar-tokens stellar-contract-utils soroban-spec; do
    echo "$p=$(grep -A1 "^name = \"$p\"$" Cargo.lock | sed -n 's/^version = "\(.*\)"/\1/p')"
  done
  echo "cargo_lock_sha256=$(shasum -a 256 Cargo.lock | cut -d' ' -f1)"
} > "$OUT/versions.txt"
SRC=(Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts/build-and-test-task-004.sh scripts/build-and-test-task-005.sh scripts/run-task-004-on-reconstructed.sh scripts/lib)
find "${SRC[@]}" -type f ! -path '*/target/*' ! -path '*/test_snapshots/*' | LC_ALL=C sort | xargs shasum -a 256 > "$OUT/sources.sha256"
pass "fontes registradas ($(wc -l < "$OUT/sources.sha256" | tr -d ' ') arquivos)"
( cd evidence/historical && shasum -a 256 -c SHA256SUMS > /dev/null ) || fail "evidence/historical alterado"
( cd dist/mandate-interfaces/v1 && shasum -a 256 -c SHA256SUMS > "$REPO/$OUT/package-v1.check" 2>&1 ) || fail "pacote v1 (TASK-004) alterado"
pass "pacote v1 (TASK-004) intacto ($(wc -l < dist/mandate-interfaces/v1/SHA256SUMS | tr -d ' ') arquivos)"
check_pinned integration-tests/expected/preserved-task-005.sha256 . "" "$OUT/preserved-task-005.r3.sha256" "$OUT/preserved-task-005.check" \
  || fail "evidência revisada da TASK-005 ou pacote v2 aprovado alterados; ver $OUT/preserved-task-005.check"
[ "$(shasum -a 256 dist/mandate-interfaces/v2/SHA256SUMS | cut -d' ' -f1)" = 3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c ] || fail "SHA256SUMS da v2 difere do aprovado"
[ "$(shasum -a 256 dist/mandate-interfaces/v1/SHA256SUMS | cut -d' ' -f1)" = 57e11ff2a0d3336836e22a036cd9b1622b100cc44c00bfd2f54720b9090f7966 ] || fail "SHA256SUMS da v1 difere do revisado"
pass "evidence/task-005 revisada e pacote v2 aprovado intactos ($(wc -l < integration-tests/expected/preserved-task-005.sha256 | tr -d ' ') arquivos, $(grep -c ': OK$' "$OUT/preserved-task-005.check") OK; $PINNED_TRANSLATED sanitizado(s) pelo mapa R3); digests v1 57e11ff2… e v2 3cd365e5…"
# R1-04: package READMEs are outside SHA256SUMS; identified here separately.
shasum -a 256 dist/mandate-interfaces/README.md dist/mandate-interfaces/v1/README.md dist/mandate-interfaces/v2/README.md > "$OUT/package-readmes.sha256"

# 1. Cargo.lock: external packages identical to the TASK-002 lock.
ext() { awk '/^\[\[package\]\]/{if(n!="")print n" "v" "s" "c; n=v=s=c=""} /^name = /{n=$3} /^version = /{v=$3} /^source = /{s=$3} /^checksum = /{c=$3} END{print n" "v" "s" "c}' "$1" | grep 'registry+' | LC_ALL=C sort; }
ext reference/task-002-native/Cargo.lock > "$OUT/.lock-ref.txt"; ext Cargo.lock > "$OUT/.lock-cur.txt"
cmp -s "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt" || fail "Cargo.lock mudou pacotes externos"
pass "Cargo.lock: $(wc -l < "$OUT/.lock-cur.txt" | tr -d ' ') pacotes externos idênticos ao lock da TASK-002"
rm -f "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt"

# 2. TASK-004 sources reconstruct from the current tree and rebuild the v1 Wasm.
REC="$RUN/task004-src"
mkdir -p "$REC"
tar --exclude=target --exclude=test_snapshots -cf - Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts | tar -xf - -C "$REC"
( cd "$REC" && patch -R -E -p1 -s < "$REPO/$OUT/task004-to-task005.diff" ) || fail "patch -R TASK-005 -> TASK-004 falhou"
( cd "$REC" && shasum -a 256 -c "$REPO/evidence/task-004-r1/sources.sha256" ) > "$OUT/task004-sources.check" 2>&1 \
  || fail "fontes da TASK-004 não reconstroem; ver $OUT/task004-sources.check"
n_rec="$(cd "$REC" && find Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts/build-and-test-task-004.sh scripts/lib -type f | wc -l | tr -d ' ')"
[ "$n_rec" = "$(wc -l < evidence/task-004-r1/sources.sha256 | tr -d ' ')" ] || fail "reconstrução da TASK-004 com arquivos extras ($n_rec)"
pass "fontes da TASK-004 reconstruídas: $n_rec arquivos = evidence/task-004-r1/sources.sha256"
export CARGO_TARGET_DIR="$RUN/wasm-v1"
mkdir -p "$RUN/out-v1"
step wasm-build-v1-rebuild "$REC" stellar contract build --locked --out-dir "$RUN/out-v1"
for n in "${NAMES[@]}"; do
  cmp -s "$RUN/out-v1/$n.wasm" "dist/mandate-interfaces/v1/wasm/$n.wasm" || fail "v1 recompilado difere do pacote v1: $n.wasm"
done
pass "v1 recompilado a partir das fontes reconstruídas = pacote v1, byte a byte"

# 3. Production graphs.
export CARGO_TARGET_DIR="$RUN/tests"
for p in mandate-gate executor rwa-token demo-identity mandate-interfaces; do
  step "tree-$p" . cargo tree --locked -p "$p" -e normal --target wasm32v1-none -f '{p} {f}'
  if grep -qE 'testutils|ed25519-dalek|rand_core|integration-tests' "$OUT/logs/tree-$p.log"; then fail "$p: dependência de teste no grafo de produção"; fi
done
pass "grafos de produção sem testutils, ed25519-dalek, rand_core ou integration-tests"

# 4. Two Wasm builds in NEW targets.
for b in a b; do
  export CARGO_TARGET_DIR="$RUN/wasm-$b"
  mkdir -p "$RUN/out-$b"
  step "wasm-build-$b" . stellar contract build --locked --out-dir "$RUN/out-$b"
  for c in mandate-gate executor rwa-token demo-identity; do
    grep -q "Compiling $c v" "$OUT/logs/wasm-build-$b.log" || fail "build $b não compilou $c"
  done
done
mkdir -p "$OUT/wasm"; rm -f "$OUT/wasm"/*.wasm
: > "$OUT/artifacts.txt"
for n in "${NAMES[@]}"; do
  cmp -s "$RUN/out-a/$n.wasm" "$RUN/out-b/$n.wasm" || fail "build não reprodutível: $n.wasm"
  cp "$RUN/out-a/$n.wasm" "$OUT/wasm/$n.wasm"
  printf '%s  %s  %s bytes\n' "$(shasum -a 256 "$OUT/wasm/$n.wasm" | cut -d' ' -f1)" "$n.wasm" "$(wc -c < "$OUT/wasm/$n.wasm" | tr -d ' ')" >> "$OUT/artifacts.txt"
done
for n in executor rwa_token demo_identity; do
  cmp -s "$OUT/wasm/$n.wasm" "dist/mandate-interfaces/v1/wasm/$n.wasm" || fail "$n.wasm mudou na TASK-005 (só o Gate deveria mudar)"
done
cmp -s "$OUT/wasm/mandate_gate.wasm" dist/mandate-interfaces/v1/wasm/mandate_gate.wasm && fail "mandate_gate.wasm igual ao v1 (eventos ausentes?)"
pass "build A = build B; só mandate_gate.wasm difere do v1 (executor, rwa_token e demo_identity idênticos)"

# 5. Interface package v2.
package_interfaces dist/mandate-interfaces/v2 "$OUT/wasm" integration-tests/abi/v2 v2 TASK-005 "local-only; pending independent review"
st=0; diff -r integration-tests/abi/v1 integration-tests/abi/v2 > "$OUT/abi-v1-to-v2.diff" || st=$?
[ "$st" -le 1 ] || fail "diff de ABI falhou"
[ "$(grep -c '^> event Mandate' "$OUT/abi-v1-to-v2.diff")" = "3" ] && [ "$(grep -c '^[<>]' "$OUT/abi-v1-to-v2.diff")" = "3" ] \
  || fail "ABI v1 -> v2 deveria acrescentar exatamente os 3 eventos; ver $OUT/abi-v1-to-v2.diff"
pass "ABI v1 -> v2: exatamente 3 acréscimos (MandateIssued, MandateRevoked, MandateExecuted)"
for e in MandateIssued MandateRevoked MandateExecuted; do
  grep -q "^pub struct $e {" dist/mandate-interfaces/v2/spec/mandate_gate.rs || fail "cliente gerado v2 sem $e"
done

# 6. TASK-002 port (native).
export CARGO_TARGET_DIR="$RUN/tests"
export MANDATE_WASM_DIR="$REPO/$OUT/wasm"
step task002-suite . cargo test --locked -p integration-tests --lib -- --test-threads=1
expect_count task002-suite 51
step task002-phase2 . cargo test --locked -p integration-tests --lib phase2:: -- --nocapture --test-threads=1
expect_count task002-phase2 35
P='^test [a-z0-9_:]+ \.\.\. '
extract task002-phase2 "$P" '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT|RAW) ' "$OUT/task002-ported-results.txt"
st=0; diff evidence/task-002-remediation/results.txt "$OUT/task002-ported-results.txt" > "$OUT/task002-ported-vs-reference.diff" || st=$?
[ "$st" -le 1 ] || fail "diff da suíte portada falhou ($st)"
same_file "$OUT/task002-ported-vs-reference.diff" integration-tests/expected/task002-ported-vs-reference.v2.diff \
  "suíte TASK-002 portada = referência, exceto o diff v2 fixado (T18 + custo dos eventos; deltas da atestação iguais)"

# 7. TASK-004 matrix on the TASK-005 code (regression), then the TASK-005 suites.
T4=(--test initialization --test authorization --test atomicity --test state --test journeys)
T5=(--test events --test independence --test single_holder --test event_schema)
step t004-native . cargo test --locked -p integration-tests "${T4[@]}" -- ::native --nocapture --test-threads=1
expect_total t004-native 27
step t004-wasm . cargo test --locked -p integration-tests "${T4[@]}" -- ::wasm --nocapture --test-threads=1
expect_total t004-wasm 27
step t005-native . cargo test --locked -p integration-tests "${T5[@]}" -- ::native --nocapture --test-threads=1
expect_total t005-native 16
step t005-wasm . cargo test --locked -p integration-tests "${T5[@]}" -- ::wasm --nocapture --test-threads=1
expect_total t005-wasm 16
step t005-plain . cargo test --locked -p integration-tests --test event_schema -- sch03 --nocapture --test-threads=1
expect_count t005-plain 1
step abi . cargo test --locked -p integration-tests --test abi -- --nocapture --test-threads=1
expect_count abi 3
step generated . cargo test --locked -p integration-tests --test generated_clients -- --nocapture --test-threads=1
expect_count generated 2
step resources . cargo test --locked -p integration-tests --test resources -- --nocapture --test-threads=1
expect_count resources 1
step resources-events . cargo test --locked -p integration-tests --test resources_events -- --nocapture --test-threads=1
expect_count resources-events 1
FAM='^(ROW|EVID|EVENT|CALL|AUTH|RAW|JOURNEY|ART|ABI|ABIREF|COST|RATIO|DELTA|SIZE) '
for x in t004-native t004-wasm t005-native t005-wasm t005-plain abi generated resources resources-events; do
  extract "$x" "$P" "$FAM" "$OUT/results-$x.txt"
done
# TASK-004 matrix: same ROW results as evidence/task-004-r1.
for m in native wasm; do
  grep '^ROW ' "evidence/task-004-r1/results-$m.txt" > "$OUT/.r1.txt"; grep '^ROW ' "$OUT/results-t004-$m.txt" > "$OUT/.r2.txt"
  st=0; diff "$OUT/.r1.txt" "$OUT/.r2.txt" > "$OUT/t004-$m-vs-r1.diff" || st=$?
  rm -f "$OUT/.r1.txt" "$OUT/.r2.txt"
  [ "$st" -eq 0 ] || fail "matriz TASK-004 ($m) mudou com a TASK-005; ver $OUT/t004-$m-vs-r1.diff"
done
pass "matriz TASK-004: 148 ROW por modo idênticas às de evidence/task-004-r1"
IDS5=(EV-01 EV-02 EV-03 EV-04 EV-05 EV-06 EV-07 EV-08 EV-09 EV-10 SCH-01 SCH-02 IND-01 IND-02 IND-03 IND-04 IND-05 IND-06 IND-07 IND-08 IND-09 IND-10 IND-11 IND-12 S5-01 S5-02 S5-03 S5-04 S5-05 S5-06)
required_ids "$OUT/results-t005-native.txt" 'native(\+adv)? *' "${IDS5[@]}"
required_ids "$OUT/results-t005-wasm.txt" 'wasm(\+adv)? *' "${IDS5[@]}"
families "$OUT/results-t005-native.txt" ROW=75 EVENT=15 EVID=20 JOURNEY=1
families "$OUT/results-t005-wasm.txt" ROW=75 EVENT=15 EVID=20 JOURNEY=1
families "$OUT/results-t005-plain.txt" ROW=1 EVID=12
families "$OUT/results-abi.txt" ART=4 ABI=41 ABIREF=8 ROW=1
families "$OUT/results-generated.txt" ROW=2
families "$OUT/results-resources-events.txt" COST=27 DELTA=9 SIZE=4
norm() { grep -E '^(ROW|EVENT) ' "$1" | sed -E -e 's/^((ROW|EVENT) \| [^|]+\| )(native|wasm)([^ |]*) +\|/\1KIND\4 |/' -e 's/Error\((Context|WasmVm), MissingValue\)/Error(*, MissingValue)/g'; }
norm "$OUT/results-t005-native.txt" > "$OUT/.n.txt"; norm "$OUT/results-t005-wasm.txt" > "$OUT/.w.txt"
st=0; diff "$OUT/.n.txt" "$OUT/.w.txt" > "$OUT/parity-t005.diff" || st=$?
rm -f "$OUT/.n.txt" "$OUT/.w.txt"
[ "$st" -eq 0 ] || fail "TASK-005: Wasm diverge do nativo; ver $OUT/parity-t005.diff"
pass "paridade TASK-005: $(grep -cE '^(ROW|EVENT) ' "$OUT/results-t005-native.txt") linhas ROW/EVENT nativas = Wasm"
for n in "${NAMES[@]}"; do
  h="$(grep " $n.wasm " "$OUT/artifacts.txt" | cut -d' ' -f1)"
  grep -q "$n.wasm instalado no endereço: $h" "$OUT/results-t004-wasm.txt" || fail "$n.wasm: hash instalado difere"
  grep -q "^$h  wasm/$n.wasm$" dist/mandate-interfaces/v2/SHA256SUMS || fail "$n.wasm: hash do pacote v2 difere"
done
pass "testes, pacote v2 e artifacts.txt referem os mesmos 4 artefatos"

# 8. Close.
shasum -a 256 -c "$OUT/sources.sha256" > "$OUT/sources.check" 2>&1 || fail "fontes mudaram durante a execução"
finalize_executables
{
  echo "sources_sha256_digest=$(shasum -a 256 "$OUT/sources.sha256" | cut -d' ' -f1)"
  for f in artifacts.txt task002-ported-results.txt executables.sha256 tools.sha256 abi-v1-to-v2.diff; do
    echo "${f}_sha256=$(shasum -a 256 "$OUT/$f" | cut -d' ' -f1)"
  done
  for x in t004-native t004-wasm t005-native t005-wasm t005-plain abi generated resources resources-events; do
    echo "results-$x.txt_sha256=$(shasum -a 256 "$OUT/results-$x.txt" | cut -d' ' -f1)"
  done
  echo "package_v1_sha256sums_sha256=$(shasum -a 256 dist/mandate-interfaces/v1/SHA256SUMS | cut -d' ' -f1)"
  echo "package_v2_sha256sums_sha256=$(shasum -a 256 dist/mandate-interfaces/v2/SHA256SUMS | cut -d' ' -f1)"
  echo "package_readmes_sha256=$(shasum -a 256 "$OUT/package-readmes.sha256" | cut -d' ' -f1)"
} > "$OUT/run-manifest.txt"
pass "resultados associados a fontes, executáveis, ferramentas e pacotes (run-manifest.txt)"
echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
