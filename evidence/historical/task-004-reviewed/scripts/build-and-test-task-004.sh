#!/usr/bin/env bash
# TASK-004: reproducible build of the four Wasm contracts and the native + Wasm
# test suites, all local.
#
# - Wasm build ONLY through `stellar contract build --locked` (never plain
#   `cargo build` as the definitive build of the contracts).
# - Every command runs alone (no pipe); its status is checked; any failure
#   ends the script with a non-zero status.
# - Evidence extraction checks sed and grep separately, and checks the
#   families and required ids with exact counts.
# - The artifacts tested are the artifacts recorded: the Wasm tests read
#   evidence/task-004/wasm/ (MANDATE_WASM_DIR), whose SHA-256 are recorded in
#   artifacts.txt, and every test prints the hash it loaded.
# - No network: no deploy, no RPC, no accounts, no keys on disk. Cargo runs
#   with --locked (dependencies from the local cache; if the cache is empty,
#   cargo would download them from crates.io).
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
OUT="evidence/task-004"
WASM="$OUT/wasm"
SPEC="$OUT/spec"
mkdir -p "$OUT" "$WASM" "$SPEC"
NAMES=(mandate_gate executor rwa_token demo_identity)

sanitize() { sed -e "s#$REPO#<repo>#g" -e "s#$HOME#<home>#g" "$1" > "$1.tmp" && mv "$1.tmp" "$1"; }
fail() { echo "FAIL: $*" | tee -a "$OUT/summary.txt"; exit 1; }
pass() { echo "PASS: $*" | tee -a "$OUT/summary.txt"; }
step() { # step <nome> <comando...>
  local name="$1"; shift
  if "$@" > "$OUT/$name.log" 2>&1; then
    sanitize "$OUT/$name.log"; pass "$name ($*)"
  else
    local st=$?; sanitize "$OUT/$name.log"; fail "$name saiu com status $st; ver $OUT/$name.log"
  fi
}
expect_count() { # expect_count <log> <n>
  grep -q "^test result: ok. $2 passed; 0 failed" "$OUT/$1.log" || fail "$1: esperado ok. $2 passed"
  pass "$1 -> $2 passed, 0 failed"
}
expect_total() { # expect_total <log> <n>: soma "N passed" de todos os binários, exige 0 failed
  local got bad
  got="$(sed -n 's/^test result: ok\. \([0-9]*\) passed; 0 failed.*/\1/p' "$OUT/$1.log" | awk '{s+=$1} END{print s+0}')"
  bad="$(grep '^test result:' "$OUT/$1.log" | grep -cv '^test result: ok\. [0-9]* passed; 0 failed' || true)"
  [ "$bad" = "0" ] && [ "$got" = "$2" ] || fail "$1: esperado $2 passed no total, obtido $got (binários com falha: $bad)"
  pass "$1 -> $2 passed no total, 0 failed ($(grep -c '^test result:' "$OUT/$1.log") binários)"
}
extract() { # extract <log> <famílias-ERE> <saída>
  local tmp="$OUT/.extract.tmp" st=0
  sed -E 's/^test [a-z0-9_:]+ \.\.\. //' "$OUT/$1.log" > "$tmp" || fail "sed falhou ao extrair $1"
  grep -E "$2" "$tmp" > "$3" || st=$?
  rm -f "$tmp"
  [ "$st" -eq 0 ] || fail "extração de $1: grep status $st (1 = nenhuma linha, >1 = erro)"
}
families() { # families <arquivo> FAM=N...
  local f="$1" kv fam n got; shift
  for kv in "$@"; do
    fam="${kv%%=*}"; n="${kv#*=}"
    got="$(grep -c "^$fam " "$f" || true)"
    [ "$got" = "$n" ] || fail "$f: família $fam com $got linhas, esperado $n"
  done
  pass "$(basename "$f"): famílias conferidas ($*)"
}
required_ids() { # required_ids <arquivo> <rótulo> <id...>
  local f="$1" label="$2" id; shift 2
  for id in "$@"; do
    grep -qE "^ROW \| ${id} +\| ${label} " "$f" || fail "$f: $id ausente para $label"
  done
  pass "$(basename "$f"): $# identificadores presentes ($label)"
}

: > "$OUT/summary.txt"

# 0. Versions and input manifest.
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
  echo "build=stellar contract build --locked (optimize default), profile.release: opt-level=z lto codegen-units=1 panic=abort strip=symbols overflow-checks"
} > "$OUT/versions.txt"
find Cargo.toml Cargo.lock rust-toolchain.toml contracts crates integration-tests scripts/build-and-test-task-004.sh \
  -type f ! -path '*/target/*' ! -path '*/test_snapshots/*' | LC_ALL=C sort | xargs shasum -a 256 > "$OUT/sources.sha256"
pass "fontes registradas ($(wc -l < "$OUT/sources.sha256" | tr -d ' ') arquivos em sources.sha256)"

# 1. Cargo.lock: external packages identical to the TASK-002 lock (only
#    workspace members change).
ext() { awk '/^\[\[package\]\]/{if(n!="")print n" "v" "s" "c; n=v=s=c=""} /^name = /{n=$3} /^version = /{v=$3} /^source = /{s=$3} /^checksum = /{c=$3} END{print n" "v" "s" "c}' "$1" | grep 'registry+' | LC_ALL=C sort; }
ext reference/task-002-native/Cargo.lock > "$OUT/.lock-ref.txt"
ext Cargo.lock > "$OUT/.lock-cur.txt"
cmp -s "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt" || { diff "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt" > "$OUT/cargo-lock-external.diff" || true; fail "Cargo.lock mudou pacotes externos; ver $OUT/cargo-lock-external.diff"; }
pass "Cargo.lock: $(wc -l < "$OUT/.lock-cur.txt" | tr -d ' ') pacotes externos idênticos ao lock da TASK-002 (só membros do workspace mudaram)"
st=0; diff -u --label "reference/task-002-native/Cargo.lock (TASK-002)" --label "Cargo.lock (TASK-004)" reference/task-002-native/Cargo.lock Cargo.lock > "$OUT/cargo-lock.diff" || st=$?
[ "$st" -le 1 ] || fail "diff do Cargo.lock falhou ($st)"
rm -f "$OUT/.lock-ref.txt" "$OUT/.lock-cur.txt"

# 2. Production dependency graph of each contract: no testutils or test-only crates.
for p in mandate-gate executor rwa-token demo-identity mandate-interfaces; do
  step "tree-$p" cargo tree --locked -p "$p" -e normal --target wasm32v1-none -f '{p} {f}'
  if grep -qE 'testutils|ed25519-dalek|rand_core|integration-tests' "$OUT/tree-$p.log"; then fail "$p: dependência de teste no grafo de produção"; fi
done
pass "grafos de produção sem testutils, ed25519-dalek, rand_core ou integration-tests"

# 3. Definitive Wasm build.
unset CARGO_TARGET_DIR CARGO_BUILD_TARGET_DIR
rm -f "$WASM"/*.wasm
step wasm-build stellar contract build --locked --out-dir "$WASM"
: > "$OUT/artifacts.txt"
for n in "${NAMES[@]}"; do
  [ -s "$WASM/$n.wasm" ] || fail "artefato ausente: $n.wasm"
  printf '%s  %s  %s bytes\n' "$(shasum -a 256 "$WASM/$n.wasm" | cut -d' ' -f1)" "$n.wasm" "$(wc -c < "$WASM/$n.wasm" | tr -d ' ')" >> "$OUT/artifacts.txt"
done
pass "4 artefatos Wasm (artifacts.txt)"

# 4. Reproducibility: second build, clean and isolated target directory.
rm -rf target/repro-build target/repro-out
mkdir -p target/repro-out
step wasm-build-repro env CARGO_TARGET_DIR="$REPO/target/repro-build" stellar contract build --locked --out-dir "$REPO/target/repro-out"
for n in "${NAMES[@]}"; do
  cmp -s "$WASM/$n.wasm" "target/repro-out/$n.wasm" || fail "build não reprodutível: $n.wasm difere"
done
pass "segunda compilação limpa e isolada: 4 artefatos idênticos byte a byte"

# 5. Specifications (local inspection of the files; no network).
for n in "${NAMES[@]}"; do
  step "spec-$n-json" stellar contract info interface --wasm "$WASM/$n.wasm" --output json-formatted
  mv "$OUT/spec-$n-json.log" "$SPEC/$n.json"
  step "spec-$n-rust" stellar contract info interface --wasm "$WASM/$n.wasm" --output rust
  mv "$OUT/spec-$n-rust.log" "$SPEC/$n.rs"
  step "meta-$n" stellar contract info meta --wasm "$WASM/$n.wasm"
  mv "$OUT/meta-$n.log" "$SPEC/$n.meta.txt"
done
pass "especificações e metadados em $SPEC/"

# 6. TASK-002 suite against the EXTRACTED contracts (native).
step task002-suite cargo test --locked -p integration-tests --lib -- --test-threads=1
expect_count task002-suite 51
step task002-phase2 cargo test --locked -p integration-tests --lib phase2:: -- --nocapture --test-threads=1
expect_count task002-phase2 35
extract task002-phase2 '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT|RAW) ' "$OUT/task002-ported-results.txt"
[ -s evidence/task-002-remediation/results.txt ] || fail "rode antes scripts/reproduce-task-002.sh (referência nativa)"
st=0; diff evidence/task-002-remediation/results.txt "$OUT/task002-ported-results.txt" > "$OUT/task002-ported-vs-reference.diff" || st=$?
[ "$st" -le 1 ] || fail "diff da suíte portada falhou ($st)"
if grep -E '^[<>] ' "$OUT/task002-ported-vs-reference.diff" | grep -vqE '^[<>] ROW \| T18 '; then
  fail "suíte TASK-002 portada diverge da referência fora de T18; ver $OUT/task002-ported-vs-reference.diff"
fi
pass "suíte TASK-002 nos contratos extraídos = referência nativa, exceto T18 ($(grep -c '^> ' "$OUT/task002-ported-vs-reference.diff" || true) linhas: created + caminhos)"

# 7. TASK-004 suites. Same scenarios, run separately per kind.
export MANDATE_WASM_DIR="$REPO/$WASM"
step t004-native cargo test --locked -p integration-tests --tests -- ::native --nocapture --test-threads=1
expect_total t004-native 27
step t004-wasm cargo test --locked -p integration-tests --tests -- ::wasm --nocapture --test-threads=1
expect_total t004-wasm 27
step t004-abi cargo test --locked -p integration-tests --test abi -- --nocapture --test-threads=1
expect_count t004-abi 1
step t004-resources cargo test --locked -p integration-tests --test resources -- --nocapture --test-threads=1
expect_count t004-resources 1
FAM='^(ROW|EVID|CALL|AUTH|RAW|JOURNEY|ART|ABI|COST|RATIO) '
extract t004-native "$FAM" "$OUT/results-native.txt"
extract t004-wasm "$FAM" "$OUT/results-wasm.txt"
extract t004-abi "$FAM" "$OUT/abi.txt"
extract t004-resources "$FAM" "$OUT/costs.txt"
MATRIX=(INIT-01 INIT-02 INIT-03 ID-01 ID-02 MINT-01 MINT-02 MINT-03 MINT-04 MINT-05 APPR-01 APPR-02 APPR-03 APPR-04
  AUTH-01 AUTH-02 AUTH-03 AUTH-04 AUTH-05 AUTH-06 AUTH-07 AUTH-08 AUTH-09 AUTH-10 AUTH-11 AUTH-12 AUTH-13
  AT-01 AT-02 AT-03 AT-04 AT-05 AT-06 AT-07 AT-08 AT-09 AT-10 AT-11 AT-12 AT-13 AT-14
  ST-01 ST-02 ST-03 ST-04 ST-05 ST-06 ST-07 ST-08 ST-09 ST-10 ST-11 J-1 J-2 SP-3a SP-3b SP-3c SP-8a SP-8b SP-9 T10 T16)
required_ids "$OUT/results-native.txt" 'native(\+adv|\+fixture)? *' "${MATRIX[@]}"
required_ids "$OUT/results-wasm.txt" 'wasm(\+adv|\+fixture)? *' "${MATRIX[@]}"
families "$OUT/results-native.txt" ROW=139 JOURNEY=2 EVID=14 CALL=8 AUTH=1 RAW=4
families "$OUT/results-wasm.txt" ROW=140 JOURNEY=2 EVID=18 CALL=8 AUTH=1 RAW=4
families "$OUT/abi.txt" ART=4 ABI=41 ROW=1
families "$OUT/costs.txt" COST=18 RATIO=7
# Parity: every ROW outcome of the Wasm artifacts equals the native one
# (label column and the host class of "function missing" normalized).
norm() { grep '^ROW ' "$1" | sed -E -e 's/^(ROW \| [^|]+\| )(native|wasm)([^ |]*) +\|/\1KIND\3 |/' -e 's/Error\((Context|WasmVm), MissingValue\)/Error(*, MissingValue)/g'; }
norm "$OUT/results-native.txt" > "$OUT/.n.txt"
norm "$OUT/results-wasm.txt" | grep -v 'hash do código em cada endereço' > "$OUT/.w.txt"
st=0; diff "$OUT/.n.txt" "$OUT/.w.txt" > "$OUT/parity.diff" || st=$?
rm -f "$OUT/.n.txt" "$OUT/.w.txt"
[ "$st" -eq 0 ] || fail "resultados Wasm divergem dos nativos; ver $OUT/parity.diff"
pass "paridade: $(grep -c '^ROW ' "$OUT/results-native.txt") linhas ROW nativas = Wasm (rótulo e classe de MissingValue normalizados)"
# The Wasm tests loaded exactly the recorded artifacts.
for n in "${NAMES[@]}"; do
  h="$(grep " $n.wasm " "$OUT/artifacts.txt" | cut -d' ' -f1)"
  grep -q "$n.wasm instalado no endereço: $h" "$OUT/results-wasm.txt" || fail "$n.wasm: hash instalado nos testes difere de artifacts.txt"
  grep -q "sha256 $h" "$OUT/abi.txt" || fail "$n.wasm: hash lido pelo teste de ABI difere de artifacts.txt"
done
pass "os testes Wasm carregaram exatamente os 4 artefatos de artifacts.txt"

# 8. Sources unchanged during the run; results bound to the manifest.
shasum -a 256 -c "$OUT/sources.sha256" > "$OUT/sources.check" 2>&1 || fail "fontes mudaram durante a execução"
{
  echo "sources_sha256_digest=$(shasum -a 256 "$OUT/sources.sha256" | cut -d' ' -f1)"
  for f in artifacts.txt results-native.txt results-wasm.txt abi.txt costs.txt task002-ported-results.txt; do
    echo "${f}_sha256=$(shasum -a 256 "$OUT/$f" | cut -d' ' -f1)"
  done
} > "$OUT/run-manifest.txt"
pass "resultados associados a sources.sha256 (run-manifest.txt)"
echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
