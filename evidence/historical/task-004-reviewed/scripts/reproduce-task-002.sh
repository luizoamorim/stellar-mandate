#!/usr/bin/env bash
# TASK-002 — reprodução independente da implementação nativa de referência
# (N-08, T20, remediação F2-03).
#
# A implementação A9-H revisada e remediada, anterior à extração para Wasm
# (TASK-004), fica congelada em reference/task-002-native/ com Cargo.lock
# próprio (idêntico ao lock da Fase 2) e MANIFEST.sha256.
#
# Regras:
# - cada `cargo` roda SOZINHO (sem pipe); o status é verificado explicitamente
#   e qualquer falha encerra o script com status != 0;
# - extração de evidências: sed e grep têm o status verificado separadamente;
#   "nenhuma linha" é erro; as famílias e os identificadores obrigatórios são
#   conferidos com contagem exata (F2-03);
# - diff informativo: status 1 (diferença) é esperado, status >1 é erro;
# - as fontes efetivas são registradas por SHA-256 antes da execução e
#   conferidas depois; results.txt fica associado a esse manifesto;
# - evidências anteriores não são regravadas (o spike e a Fase 2 são
#   comparados, não sobrescritos).
# Nada é enviado à rede além do download de dependências do crates.io (se o
# cache estiver vazio). Sem deploy, sem contas, sem chaves.
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
CRATE="reference/task-002-native"
OUT="evidence/task-002-remediation"
mkdir -p "$OUT"

sanitize() { sed -e "s#$REPO#<repo>#g" -e "s#$HOME#<home>#g" "$1" > "$1.tmp" && mv "$1.tmp" "$1"; }
fail() { echo "FAIL: $*" | tee -a "$OUT/summary.txt"; exit 1; }
pass() { echo "PASS: $*" | tee -a "$OUT/summary.txt"; }
step() { # step <nome> <dir> <comando...>: grava o log, verifica o status, sanitiza
  local name="$1" dir="$2"; shift 2
  if (cd "$dir" && "$@") > "$OUT/$name.log" 2>&1; then
    sanitize "$OUT/$name.log"; pass "$name ($dir: $*)"
  else
    local st=$?; sanitize "$OUT/$name.log"; fail "$name saiu com status $st; ver $OUT/$name.log"
  fi
}
expect_count() { # expect_count <log> <n>: exige "test result: ok. <n> passed; 0 failed"
  grep -q "^test result: ok. $2 passed; 0 failed" "$OUT/$1.log" || fail "$1: esperado ok. $2 passed"
  pass "$1 -> $2 passed, 0 failed"
}
extract() { # extract <log> <prefixo-sed> <famílias-ERE> <saída>
  local tmp="$OUT/.extract.tmp" st=0
  sed -E "s/$2//" "$OUT/$1.log" > "$tmp" || fail "sed falhou ao extrair $1"
  grep -E "$3" "$tmp" > "$4" || st=$?
  rm -f "$tmp"
  [ "$st" -eq 0 ] || fail "extração de $1: grep status $st (1 = nenhuma linha, >1 = erro)"
}
families() { # families <arquivo> FAM=N...: contagem exata por família
  local f="$1" kv fam n got; shift
  for kv in "$@"; do
    fam="${kv%%=*}"; n="${kv#*=}"
    got="$(grep -c "^$fam " "$f" || true)"
    [ "$got" = "$n" ] || fail "$f: família $fam com $got linhas, esperado $n"
  done
  local total; total="$(wc -l < "$f" | tr -d ' ')"
  pass "$(basename "$f"): famílias conferidas ($*), $total linhas"
}
required_ids() { # required_ids <arquivo> <id...>: cada id em ao menos uma linha ROW/REGR
  local f="$1" id; shift
  for id in "$@"; do
    grep -qE "^(ROW|REGR) \| ${id} +\|" "$f" || fail "$f: identificador obrigatório ausente: $id"
  done
  pass "$(basename "$f"): $# identificadores obrigatórios presentes"
}

: > "$OUT/summary.txt"
{
  echo "commit_base=$(git rev-parse HEAD)"
  echo "branch=$(git rev-parse --abbrev-ref HEAD)"
  echo "rustc=$(rustc --version)"
  echo "cargo=$(cargo --version)"
  for p in soroban-sdk soroban-env-host stellar-tokens stellar-contract-utils; do
    echo "$p=$(grep -A1 "^name = \"$p\"$" "$CRATE/Cargo.lock" | sed -n 's/^version = "\(.*\)"/\1/p')"
  done
  echo "cargo_lock_sha256=$(shasum -a 256 "$CRATE/Cargo.lock" | cut -d' ' -f1)"
} > "$OUT/versions.txt"

# Fontes efetivas (o SHA-base não identifica arquivos novos, F2-03).
find "$CRATE/Cargo.toml" "$CRATE/Cargo.lock" "$CRATE/src" -type f | LC_ALL=C sort | xargs shasum -a 256 > "$OUT/sources.sha256"
shasum -a 256 scripts/reproduce-task-002.sh >> "$OUT/sources.sha256"
( cd "$CRATE" && shasum -a 256 -c MANIFEST.sha256 ) > "$OUT/manifest.check" 2>&1 \
  || fail "reference/task-002-native difere do MANIFEST.sha256; ver $OUT/manifest.check"
pass "reference/task-002-native confere com MANIFEST.sha256 ($(wc -l < "$CRATE/MANIFEST.sha256" | tr -d ' ') arquivos)"

# Evidências preservadas: hashes registrados antes da Fase 2 e no parecer da Fase 2.
cat > "$OUT/preserved.expected" <<'EOF'
9a069aeb0c9a2b2e8678f270098442022c18b924081509cd79ea51dbe0292815  reference/task-002-native/Cargo.lock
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
EOF
shasum -a 256 -c "$OUT/preserved.expected" > "$OUT/preserved.check" 2>&1 || fail "evidência preservada foi alterada; ver $OUT/preserved.check"
pass "evidências anteriores intactas ($(wc -l < "$OUT/preserved.expected" | tr -d ' ') arquivos)"

# 0. Diretório de build dedicado e limpeza do pacote: impede reutilizar um
#    binário compilado de outra árvore com os mesmos caminhos relativos
#    (o Cargo decide frescor por mtime). Dependências continuam em cache.
unset CARGO_TARGET_DIR CARGO_BUILD_TARGET_DIR
export CARGO_TARGET_DIR="$REPO/$CRATE/target"
step clean "$CRATE" cargo clean --locked -p mandate-spike
# 1. Código definitivo de referência compila sozinho (no_std, sem fixtures nem testes).
step build "$CRATE" cargo build --locked --lib
# 2. Suíte completa.
step suite "$CRATE" cargo test --locked --lib -- --test-threads=1
expect_count suite 51
# 3. T01: os 16 cenários originais portados.
step original16 "$CRATE" cargo test --locked --lib -- --test-threads=1 tests:: signed::
expect_count original16 16
# 4. T02: os 6 assinados, separadamente.
step signed6 "$CRATE" cargo test --locked --lib signed:: -- --nocapture --test-threads=1
expect_count signed6 6
# 5. Fase 2 + remediação, com evidências.
step phase2 "$CRATE" cargo test --locked --lib phase2:: -- --nocapture --test-threads=1
expect_count phase2 35
extract phase2 '^test phase2::[a-z0-9_:]+ \.\.\. ' '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT|RAW) ' "$OUT/results.txt"
families "$OUT/results.txt" ROW=140 REGR=13 COST=15 DELTA=3 EVID=14 DIFF=3 CALL=25 AUTH=1 EXPECT=1 RAW=5
required_ids "$OUT/results.txt" SP-1 SP-2 SP-3a SP-3b SP-3c SP-4a SP-4b SP-4c SP-4d SP-4e SP-4f SP-4g SP-5 \
  SP-7 SP-8a SP-8b SP-9 T05/SP-4c T08 T09 T10 T11 T12 T13 T14 T15 T16 T17 T18 \
  R-1 R-2 R-3 R-4a R-4b R-5 N-03 N-04 G6 C-POS C-PAIR C-AMT C-DIRECT

# 6. Spike histórico: reexecução sem regravar spikes/task-002-a9h/results.txt.
#    (O run-spike.sh original fica como está: ele mascarava falhas do cargo
#    pelo pipe, defeito N-08; este passo o substitui.)
export CARGO_TARGET_DIR="$REPO/spikes/task-002-a9h/target"
step spike-clean spikes/task-002-a9h cargo clean --locked -p mandate-spike-a9h
step spike-rerun spikes/task-002-a9h cargo test --locked --lib -- --nocapture --test-threads=1
expect_count spike-rerun 16
extract spike-rerun '^test spike::[a-z0-9_]+ \.\.\. ' '^(ROW|EVID|COST|CALL|TREE)|^test result|^warning' "$OUT/spike-rerun-results.txt"
st=0
diff <(grep -v '^test result' spikes/task-002-a9h/results.txt) <(grep -v '^test result' "$OUT/spike-rerun-results.txt") > "$OUT/spike-diff.txt" || st=$?
[ "$st" -eq 0 ] || fail "spike diverge do histórico ou diff falhou (status $st); ver $OUT/spike-diff.txt"
pass "spike reproduz results.txt histórico (exceto a linha de tempo)"

# 7. Baseline A0 versus o commit 97a9c6a (informativo: só renomeações e acréscimos marcados).
git show 97a9c6a:src/lib.rs > "$OUT/.a0-full.rs" || fail "git show 97a9c6a:src/lib.rs falhou"
sed -n '12,181p' "$OUT/.a0-full.rs" > "$OUT/.a0-97a9c6a.rs" || fail "sed do A0 falhou"
st=0
diff -u --label "97a9c6a:src/lib.rs (linhas 12-181)" --label "src/phase2/a0.rs" "$OUT/.a0-97a9c6a.rs" "$CRATE/src/phase2/a0.rs" > "$OUT/a0-vs-97a9c6a.diff" || st=$?
rm -f "$OUT/.a0-full.rs" "$OUT/.a0-97a9c6a.rs"
[ "$st" -le 1 ] || fail "diff do A0 falhou com status $st"
cmp -s "$OUT/a0-vs-97a9c6a.diff" evidence/task-002-phase2/a0-vs-97a9c6a.diff || fail "diff do A0 mudou em relação à Fase 2"
pass "diff A0 x 97a9c6a idêntico ao da Fase 2 (status $st, diferença esperada)"

# 8. As fontes não mudaram durante a execução; results.txt associado ao manifesto.
shasum -a 256 -c "$OUT/sources.sha256" > "$OUT/sources.check" 2>&1 || fail "fontes mudaram durante a execução"
{
  echo "sources_sha256_digest=$(shasum -a 256 "$OUT/sources.sha256" | cut -d' ' -f1)"
  echo "results_sha256=$(shasum -a 256 "$OUT/results.txt" | cut -d' ' -f1)"
  echo "spike_rerun_results_sha256=$(shasum -a 256 "$OUT/spike-rerun-results.txt" | cut -d' ' -f1)"
} > "$OUT/run-manifest.txt"
pass "results.txt associado a sources.sha256 (run-manifest.txt)"

echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
