#!/usr/bin/env bash
# TASK-002 Fase 2 — reprodução independente (N-08, T20).
#
# Regras:
# - cada `cargo` roda SOZINHO (sem pipe); o status é verificado explicitamente
#   e qualquer falha encerra o script com status != 0;
# - filtros (sed/grep) só leem logs já gravados de execuções bem-sucedidas;
# - evidências anteriores (results.txt da raiz, spikes/task-002-a9h/*) não são
#   regravadas: o spike é reexecutado para um diretório novo e comparado.
# Nada é enviado à rede além do download de dependências do crates.io (se o
# cache estiver vazio). Sem deploy, sem contas, sem chaves.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
OUT="evidence/task-002-phase2"
mkdir -p "$OUT"

sanitize() { sed -e "s#$ROOT#<repo>#g" -e "s#$HOME#<home>#g" "$1" > "$1.tmp" && mv "$1.tmp" "$1"; }
fail() { echo "FAIL: $*" | tee -a "$OUT/summary.txt"; exit 1; }
step() { # step <nome> <comando...>: grava o log, verifica o status, sanitiza
  local name="$1"; shift
  if "$@" > "$OUT/$name.log" 2>&1; then
    sanitize "$OUT/$name.log"; echo "PASS: $name ($*)" | tee -a "$OUT/summary.txt"
  else
    local st=$?; sanitize "$OUT/$name.log"; fail "$name saiu com status $st; ver $OUT/$name.log"
  fi
}
expect_count() { # expect_count <log> <n>: exige "test result: ok. <n> passed; 0 failed"
  grep -q "^test result: ok. $2 passed; 0 failed" "$OUT/$1.log" || fail "$1: esperado ok. $2 passed"
  echo "PASS: $1 -> $2 passed, 0 failed" | tee -a "$OUT/summary.txt"
}

: > "$OUT/summary.txt"
{
  echo "commit_base=$(git rev-parse HEAD)"
  echo "branch=$(git rev-parse --abbrev-ref HEAD)"
  echo "rustc=$(rustc --version)"
  echo "cargo=$(cargo --version)"
  for p in soroban-sdk soroban-env-host stellar-tokens stellar-contract-utils; do
    echo "$p=$(grep -A1 "^name = \"$p\"$" Cargo.lock | sed -n 's/^version = "\(.*\)"/\1/p')"
  done
  echo "cargo_lock_sha256=$(shasum -a 256 Cargo.lock | cut -d' ' -f1)"
} > "$OUT/versions.txt"

# Evidências preservadas (hashes registrados antes da Fase 2).
cat > "$OUT/preserved.expected" <<'EOF'
9a069aeb0c9a2b2e8678f270098442022c18b924081509cd79ea51dbe0292815  Cargo.lock
2c5da1a134381ace386d5591f674126c570e932ffd2603baada622567e9d8b7d  results.txt
e2eaec41b628e1d85d43cddba3e869a7cbc9a5103172bd710c2b67a478fe3769  docs/TASK-002-DESIGN.md
9724e37e8f04ad2820f97ddf18f091dc2ae35d57eb8c8f95873b7e39bc6704fc  spikes/task-002-a9h/Cargo.lock
8e244dc85ee57cfb0dc463b0c46406652ff68d1b7dffeae3dd8a558e0186eef0  spikes/task-002-a9h/Cargo.toml
1fb9346a7dd42bd8e7e286ac390f119649aee5b96bac6ce90bfbb7d74f4dfe5f  spikes/task-002-a9h/README.md
1a4785ac42f0d2c6170993506a350532b77486abda249af6a53c2c0d2397cb6e  spikes/task-002-a9h/results.txt
d73460ee9b428c05244653f49f1c245805d17052fdc0e6bf975245c851ef3ed2  spikes/task-002-a9h/run-spike.sh
b0ae08f63716c4db7ad3a45abb46fc693556e6c131a58c1364dfd8990d3f39ac  spikes/task-002-a9h/src/lib.rs
01b09beeac37db337c69e0979b0c0f4f639a713de504401fc63bbc15e2c1fe8b  spikes/task-002-a9h/src/spike.rs
EOF
shasum -a 256 -c "$OUT/preserved.expected" > "$OUT/preserved.check" 2>&1 || fail "evidência preservada foi alterada; ver $OUT/preserved.check"
echo "PASS: evidências anteriores intactas (10 arquivos)" | tee -a "$OUT/summary.txt"

# 1. Código definitivo compila sozinho (no_std, sem fixtures nem testes).
step build cargo build --locked --lib
# 2. Suíte completa.
step suite cargo test --locked --lib -- --test-threads=1
expect_count suite 50
# 3. T01: os 16 cenários originais portados.
step original16 cargo test --locked --lib -- --test-threads=1 tests:: signed::
expect_count original16 16
# 4. T02: os 6 assinados, separadamente.
step signed6 cargo test --locked --lib signed:: -- --nocapture --test-threads=1
expect_count signed6 6
# 5. Fase 2 com evidências.
step phase2 cargo test --locked --lib phase2:: -- --nocapture --test-threads=1
expect_count phase2 34
sed -E 's/^test phase2::[a-z0-9_:]+ \.\.\. //' "$OUT/phase2.log" \
  | grep -E '^(ROW|REGR|COST|DELTA|EVID|DIFF|CALL|AUTH|EXPECT) ' > "$OUT/results.txt" || true
[ -s "$OUT/results.txt" ] || fail "results.txt vazio"
echo "PASS: results.txt com $(wc -l < "$OUT/results.txt" | tr -d ' ') linhas de evidência" | tee -a "$OUT/summary.txt"

# 6. Spike histórico: reexecução sem regravar spikes/task-002-a9h/results.txt.
#    (O run-spike.sh original fica como está: ele mascarava falhas do cargo
#    pelo pipe, defeito N-08; este passo o substitui.)
if (cd spikes/task-002-a9h && cargo test --locked --lib -- --nocapture --test-threads=1) > "$OUT/spike-rerun.log" 2>&1; then
  sanitize "$OUT/spike-rerun.log"
  echo "PASS: spike-rerun (cargo test do spike)" | tee -a "$OUT/summary.txt"
else
  sanitize "$OUT/spike-rerun.log"; fail "spike-rerun falhou; ver $OUT/spike-rerun.log"
fi
expect_count spike-rerun 16
sed -E 's/^test spike::[a-z0-9_]+ \.\.\. //' "$OUT/spike-rerun.log" \
  | grep -E '^(ROW|EVID|COST|CALL|TREE)|^test result|^warning' > "$OUT/spike-rerun-results.txt" || true
if diff <(grep -v '^test result' spikes/task-002-a9h/results.txt) <(grep -v '^test result' "$OUT/spike-rerun-results.txt") > "$OUT/spike-diff.txt"; then
  echo "PASS: spike reproduz results.txt histórico (exceto a linha de tempo)" | tee -a "$OUT/summary.txt"
else
  fail "spike diverge do histórico; ver $OUT/spike-diff.txt"
fi

# 7. Baseline A0 versus o commit 97a9c6a (informativo: só renomeações e acréscimos marcados).
git show 97a9c6a:src/lib.rs | sed -n '12,181p' > "$OUT/a0-97a9c6a.rs"
diff -u --label "97a9c6a:src/lib.rs (linhas 12-181)" --label "src/phase2/a0.rs" "$OUT/a0-97a9c6a.rs" src/phase2/a0.rs > "$OUT/a0-vs-97a9c6a.diff" || true
rm -f "$OUT/a0-97a9c6a.rs"
echo "INFO: diff A0 x 97a9c6a em $OUT/a0-vs-97a9c6a.diff" | tee -a "$OUT/summary.txt"

echo "OK: todas as verificações passaram" | tee -a "$OUT/summary.txt"
