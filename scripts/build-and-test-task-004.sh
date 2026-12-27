#!/usr/bin/env bash
# TASK-004: reproducible build of the four Wasm contracts, the versioned
# interface package v1 and the native + Wasm suites. All local and offline.
# Remediation of the TASK-004 review (W-01, W-02, W-03, W-05).
#
# - Wasm built ONLY with `stellar contract build --locked`, twice, each time in
#   a NEW target (build root new per run: wasm-a, wasm-b), and compared byte
#   for byte with each other and with the reviewed artifacts
#   (evidence/task-004/wasm, frozen).
# - Tests compiled in a new target (tests); every executable invoked is hashed.
# - Interface package v1 (dist/mandate-interfaces/v1): specs with stdout
#   separated from stderr, JSON parsed, generated Rust clients compiled and
#   exercised (tests/generated_clients.rs), canonical ABI compared with
#   integration-tests/abi/v1 (tests/abi.rs).
# - The TASK-002 port may differ from the reference ONLY by the three verified
#   T18 lines (integration-tests/expected/task002-ported-vs-reference.v1.diff).
# Valid for the TASK-004 sources. For TASK-005 use build-and-test-task-005.sh.
# Output: evidence/task-004-r1/.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
OUT="evidence/task-004-r1"
NAMES=(mandate_gate executor rwa_token demo_identity)
# shellcheck source=lib/evidence.sh
. scripts/lib/evidence.sh
mkdir -p "$OUT"
ev_init
new_run_root task004
record_tools

{
  echo "commit_base=$(git rev-parse HEAD)"
  echo "branch=$(git rev-parse --abbrev-ref HEAD)"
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
find Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts/build-and-test-task-004.sh scripts/lib \
  -type f ! -path '*/target/*' ! -path '*/test_snapshots/*' | LC_ALL=C sort | xargs shasum -a 256 > "$OUT/sources.sha256"
pass "fontes registradas ($(wc -l < "$OUT/sources.sha256" | tr -d ' ') arquivos)"
( cd evidence/historical && shasum -a 256 -c SHA256SUMS > /dev/null ) || fail "evidence/historical alterado"
( cd evidence/task-004/wasm && shasum -a 256 -c - > /dev/null ) <<'EOF' || fail "artefatos revisados da TASK-004 alterados"
fb237fa9a96dd1567840585e52a6365450e2ad54d13b8480829b71212ea8ed7d  mandate_gate.wasm
ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f  executor.wasm
60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3  rwa_token.wasm
16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917  demo_identity.wasm
EOF
pass "artefatos revisados (evidence/task-004/wasm) e evidence/historical intactos"

# 1. Cargo.lock: external packages identical to the TASK-002 lock.
ext() { awk '/^\[\[package\]\]/{if(n!="")print n" "v" "s" "c; n=v=s=c=""} /^name = /{n=$3} /^version = /{v=$3} /^source = /{s=$3} /^checksum = /{c=$3} END{print n" "v" "s" "c}' "$1" | grep 'registry+' | LC_ALL=C sort; }
ext reference/task-002-native/Cargo.lock > "$OUT/.lock-ref.txt"; ext Cargo.lock > "$OUT/.lock-cur.txt"
cmp -s "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt" || fail "Cargo.lock mudou pacotes externos"
pass "Cargo.lock: $(wc -l < "$OUT/.lock-cur.txt" | tr -d ' ') pacotes externos idênticos ao lock da TASK-002"
rm -f "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt"

# 2. Production graphs.
export CARGO_TARGET_DIR="$RUN/tests"
for p in mandate-gate executor rwa-token demo-identity mandate-interfaces; do
  step "tree-$p" . cargo tree --locked -p "$p" -e normal --target wasm32v1-none -f '{p} {f}'
  if grep -qE 'testutils|ed25519-dalek|rand_core|integration-tests' "$OUT/logs/tree-$p.log"; then fail "$p: dependência de teste no grafo de produção"; fi
done
pass "grafos de produção sem testutils, ed25519-dalek, rand_core ou integration-tests"

# 3. Two Wasm builds, each in a NEW target, compared with each other and with the reviewed bytes.
for b in a b; do
  export CARGO_TARGET_DIR="$RUN/wasm-$b"
  mkdir -p "$RUN/out-$b"
  step "wasm-build-$b" . stellar contract build --locked --out-dir "$RUN/out-$b"
  for c in mandate-gate executor rwa-token demo-identity; do
    grep -q "Compiling $c v" "$OUT/logs/wasm-build-$b.log" || fail "build $b não compilou $c (target não era novo?)"
  done
done
pass "duas compilações em targets novos (wasm-a, wasm-b): os quatro crates compilados em cada uma"
mkdir -p "$OUT/wasm"; rm -f "$OUT/wasm"/*.wasm
: > "$OUT/artifacts.txt"
for n in "${NAMES[@]}"; do
  cmp -s "$RUN/out-a/$n.wasm" "$RUN/out-b/$n.wasm" || fail "build não reprodutível: $n.wasm"
  cmp -s "$RUN/out-a/$n.wasm" "evidence/task-004/wasm/$n.wasm" || fail "$n.wasm difere do artefato revisado"
  cp "$RUN/out-a/$n.wasm" "$OUT/wasm/$n.wasm"
  printf '%s  %s  %s bytes\n' "$(shasum -a 256 "$OUT/wasm/$n.wasm" | cut -d' ' -f1)" "$n.wasm" "$(wc -c < "$OUT/wasm/$n.wasm" | tr -d ' ')" >> "$OUT/artifacts.txt"
done
pass "4 artefatos: build A = build B = artefatos revisados da TASK-004"

# 4. Interface package v1 (W-01).
package_interfaces dist/mandate-interfaces/v1 "$OUT/wasm" integration-tests/abi/v1 v1 TASK-004 "local-only; reviewed PASS_WITH_CONDITIONS; remediated W-01..W-05"

# 5. TASK-002 suite against the extracted contracts (native).
export CARGO_TARGET_DIR="$RUN/tests"
export MANDATE_WASM_DIR="$REPO/$OUT/wasm"
step task002-suite . cargo test --locked -p integration-tests --lib -- --test-threads=1
expect_count task002-suite 51
step task002-phase2 . cargo test --locked -p integration-tests --lib phase2:: -- --nocapture --test-threads=1
expect_count task002-phase2 35
extract task002-phase2 '^test [a-z0-9_:]+ \.\.\. ' '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT|RAW) ' "$OUT/task002-ported-results.txt"
st=0; diff evidence/task-002-remediation/results.txt "$OUT/task002-ported-results.txt" > "$OUT/task002-ported-vs-reference.diff" || st=$?
[ "$st" -le 1 ] || fail "diff da suíte portada falhou ($st)"
same_file "$OUT/task002-ported-vs-reference.diff" integration-tests/expected/task002-ported-vs-reference.v1.diff \
  "suíte TASK-002 portada = referência, exceto exatamente as 3 linhas T18 verificadas (W-05)"

# 6. TASK-004 suites.
step t004-native . cargo test --locked -p integration-tests --tests -- ::native --nocapture --test-threads=1
expect_total t004-native 27
step t004-wasm . cargo test --locked -p integration-tests --tests -- ::wasm --nocapture --test-threads=1
expect_total t004-wasm 27
step t004-abi . cargo test --locked -p integration-tests --test abi -- --nocapture --test-threads=1
expect_count t004-abi 2
step t004-generated . cargo test --locked -p integration-tests --test generated_clients -- --nocapture --test-threads=1
expect_count t004-generated 1
step t004-resources . cargo test --locked -p integration-tests --test resources -- --nocapture --test-threads=1
expect_count t004-resources 1
P='^test [a-z0-9_:]+ \.\.\. '
FAM='^(ROW|EVID|CALL|AUTH|RAW|JOURNEY|ART|ABI|ABIREF|COST|RATIO) '
extract t004-native "$P" "$FAM" "$OUT/results-native.txt"
extract t004-wasm "$P" "$FAM" "$OUT/results-wasm.txt"
extract t004-abi "$P" "$FAM" "$OUT/abi.txt"
extract t004-generated "$P" "$FAM" "$OUT/generated-clients.txt"
extract t004-resources "$P" "$FAM" "$OUT/costs.txt"
MATRIX=(INIT-01 INIT-02 INIT-03 ID-01 ID-02 MINT-01 MINT-02 MINT-03 MINT-04 MINT-05 APPR-01 APPR-02 APPR-03 APPR-04
  AUTH-01 AUTH-02 AUTH-03 AUTH-04 AUTH-05 AUTH-06 AUTH-07 AUTH-08 AUTH-09 AUTH-10 AUTH-11 AUTH-12 AUTH-13
  AT-01 AT-02 AT-03 AT-04 AT-05 AT-06 AT-07 AT-08 AT-09 AT-10 AT-11 AT-12 AT-13 AT-14
  ST-01 ST-02 ST-03 ST-04 ST-05 ST-06 ST-07 ST-08 ST-09 ST-10 ST-11 J-1 J-2 SP-3a SP-3b SP-3c SP-8a SP-8b SP-9 T10 T16)
required_ids "$OUT/results-native.txt" 'native(\+adv|\+fixture)? *' "${MATRIX[@]}"
required_ids "$OUT/results-wasm.txt" 'wasm(\+adv|\+fixture)? *' "${MATRIX[@]}"
families "$OUT/results-native.txt" ROW=148 JOURNEY=2 EVID=11 CALL=8 AUTH=1 RAW=4
families "$OUT/results-wasm.txt" ROW=149 JOURNEY=2 EVID=15 CALL=8 AUTH=1 RAW=4
families "$OUT/abi.txt" ART=4 ABI=41 ABIREF=4 ROW=1
families "$OUT/generated-clients.txt" ROW=1
families "$OUT/costs.txt" COST=18 RATIO=7
norm() { grep '^ROW ' "$1" | sed -E -e 's/^(ROW \| [^|]+\| )(native|wasm)([^ |]*) +\|/\1KIND\3 |/' -e 's/Error\((Context|WasmVm), MissingValue\)/Error(*, MissingValue)/g'; }
norm "$OUT/results-native.txt" > "$OUT/.n.txt"
norm "$OUT/results-wasm.txt" | grep -v 'hash do código em cada endereço' > "$OUT/.w.txt"
st=0; diff "$OUT/.n.txt" "$OUT/.w.txt" > "$OUT/parity.diff" || st=$?
rm -f "$OUT/.n.txt" "$OUT/.w.txt"
[ "$st" -eq 0 ] || fail "resultados Wasm divergem dos nativos; ver $OUT/parity.diff"
pass "paridade: $(grep -c '^ROW ' "$OUT/results-native.txt") linhas ROW nativas = Wasm"
for n in "${NAMES[@]}"; do
  h="$(grep " $n.wasm " "$OUT/artifacts.txt" | cut -d' ' -f1)"
  grep -q "$n.wasm instalado no endereço: $h" "$OUT/results-wasm.txt" || fail "$n.wasm: hash instalado difere"
  grep -q "sha256 $h" "$OUT/abi.txt" || fail "$n.wasm: hash lido pelo teste de ABI difere"
  grep -q "^$h  wasm/$n.wasm$" dist/mandate-interfaces/v1/SHA256SUMS || fail "$n.wasm: hash do pacote v1 difere"
done
pass "testes, pacote v1 e artifacts.txt referem os mesmos 4 artefatos"

# 7. Close.
shasum -a 256 -c "$OUT/sources.sha256" > "$OUT/sources.check" 2>&1 || fail "fontes mudaram durante a execução"
finalize_executables
{
  echo "sources_sha256_digest=$(shasum -a 256 "$OUT/sources.sha256" | cut -d' ' -f1)"
  for f in artifacts.txt results-native.txt results-wasm.txt abi.txt generated-clients.txt costs.txt task002-ported-results.txt executables.sha256 tools.sha256; do
    echo "${f}_sha256=$(shasum -a 256 "$OUT/$f" | cut -d' ' -f1)"
  done
  echo "package_v1_sha256sums_sha256=$(shasum -a 256 dist/mandate-interfaces/v1/SHA256SUMS | cut -d' ' -f1)"
} > "$OUT/run-manifest.txt"
pass "resultados associados a fontes, executáveis, ferramentas e pacote (run-manifest.txt)"
echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
