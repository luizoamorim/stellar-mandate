# shellcheck shell=bash
# Shared helpers for the Mandate evidence scripts (sourced, not executed).
# Requires REPO (repository root) and OUT (evidence directory, relative to REPO).
#
# Guarantees (TASK-004 review W-02):
# - every run compiles in a NEW build root (target/runs/<prefix>-<utc>-<pid>-<rand>),
#   one subdirectory per step family; the root must not exist beforehand,
#   so no executable can be reused from another tree or an earlier run;
# - fully offline: CARGO_NET_OFFLINE=true (Cargo fails instead of
#   downloading), STELLAR_DISABLE_UPDATE_CHECK=true (no CLI update check);
# - every command is recorded (commands.txt) and run alone, with its status checked;
# - every test executable cargo reports as "Running" is hashed
#   (executables.sha256), together with the toolchain binaries (tools.sha256).

export CARGO_NET_OFFLINE=true CARGO_INCREMENTAL=0 STELLAR_DISABLE_UPDATE_CHECK=true
unset CARGO_TARGET_DIR CARGO_BUILD_TARGET_DIR CARGO_BUILD_DIR

ev_init() {
  mkdir -p "$OUT/logs"
  : > "$OUT/summary.txt"
  : > "$OUT/commands.txt"
  : > "$OUT/executables.sha256"
}
sanitize() { sed -e "s#$REPO#<repo>#g" -e "s#$HOME#<home>#g" "$1" > "$1.tmp" && mv "$1.tmp" "$1"; }
# record_cmd <line>: appends one command line to commands.txt with the same
# markers as the logs (TASK-005 R3: no absolute personal path is recorded).
record_cmd() { printf '%s\n' "$1" | sed -e "s#$REPO#<repo>#g" -e "s#$HOME#<home>#g" >> "$OUT/commands.txt"; }
fail() { echo "FAIL: $*" | tee -a "$OUT/summary.txt"; exit 1; }
pass() { echo "PASS: $*" | tee -a "$OUT/summary.txt"; }

# new_run_root <prefix>: sets RUN to a build root that did not exist.
new_run_root() {
  RUN="$REPO/target/runs/$1-$(date -u +%Y%m%dT%H%M%SZ)-$$-$RANDOM"
  [ ! -e "$RUN" ] || fail "raiz de compilação já existe: $RUN"
  mkdir -p "$RUN"
  echo "run_root=${RUN#"$REPO"/}" >> "$OUT/summary.txt"
  # The build root is removed on exit (hashes are recorded before), unless
  # MANDATE_KEEP_RUN=1: each root is several GB and is never reused anyway.
  if [ "${MANDATE_KEEP_RUN:-0}" != "1" ]; then trap 'rm -rf "$RUN"' EXIT; fi
}

# hash_running <log> <dir>: hashes every executable reported as "Running" in the log.
hash_running() {
  local log="$1" dir="$2" p abs
  while IFS= read -r p; do
    case "$p" in /*) abs="$p" ;; *) abs="$dir/$p" ;; esac
    [ -f "$abs" ] || fail "executável relatado e ausente: $p"
    printf '%s  %s\n' "$(shasum -a 256 "$abs" | cut -d' ' -f1)" "${abs#"$REPO"/}" >> "$OUT/executables.sha256"
  done < <(sed -n 's/^ *Running .* (\(.*\))$/\1/p' "$log")
}

# step <name> <dir> <command...>: stdout+stderr -> logs/<name>.log
step() {
  local name="$1" dir="$2"; shift 2
  record_cmd "$(printf '%s | %s | CARGO_TARGET_DIR=%s | %s' "$name" "$dir" "${CARGO_TARGET_DIR:+${CARGO_TARGET_DIR#"$REPO"/}}" "$*")"
  if (cd "$dir" && "$@") > "$OUT/logs/$name.log" 2>&1; then
    hash_running "$OUT/logs/$name.log" "$REPO/$dir"
    sanitize "$OUT/logs/$name.log"; pass "$name"
  else
    local st=$?; sanitize "$OUT/logs/$name.log"; fail "$name saiu com status $st; ver $OUT/logs/$name.log"
  fi
}

# step_out <name> <stdout-file> <command...>: stdout -> file (data), stderr -> logs/<name>.stderr.log
step_out() {
  local name="$1" dest="$2"; shift 2
  record_cmd "$(printf '%s | . | stdout=%s | %s' "$name" "$dest" "$*")"
  if "$@" > "$dest" 2> "$OUT/logs/$name.stderr.log"; then
    sanitize "$OUT/logs/$name.stderr.log"; pass "$name (stdout -> $dest)"
  else
    local st=$?; sanitize "$OUT/logs/$name.stderr.log"; fail "$name saiu com status $st"
  fi
}

expect_count() { # expect_count <log-name> <n>
  grep -q "^test result: ok. $2 passed; 0 failed" "$OUT/logs/$1.log" || fail "$1: esperado ok. $2 passed"
  pass "$1 -> $2 passed, 0 failed"
}
expect_total() { # expect_total <log-name> <n>: soma de todos os binários, exige 0 failed
  local got bad
  got="$(sed -n 's/^test result: ok\. \([0-9]*\) passed; 0 failed.*/\1/p' "$OUT/logs/$1.log" | awk '{s+=$1} END{print s+0}')"
  bad="$(grep '^test result:' "$OUT/logs/$1.log" | grep -cv '^test result: ok\. [0-9]* passed; 0 failed' || true)"
  [ "$bad" = "0" ] && [ "$got" = "$2" ] || fail "$1: esperado $2 passed no total, obtido $got (binários com falha: $bad)"
  pass "$1 -> $2 passed no total, 0 failed ($(grep -c '^test result:' "$OUT/logs/$1.log") binários)"
}
extract() { # extract <log-name> <prefixo-sed> <famílias-ERE> <saída>
  local tmp="$OUT/.extract.tmp" st=0
  sed -E "s/$2//" "$OUT/logs/$1.log" > "$tmp" || fail "sed falhou ao extrair $1"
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
  pass "$(basename "$f"): famílias conferidas ($*)"
}
required_ids() { # required_ids <arquivo> <rótulo-ERE> <id...>
  local f="$1" label="$2" id; shift 2
  for id in "$@"; do
    grep -qE "^ROW \| ${id} +\| ${label} " "$f" || fail "$f: $id ausente ($label)"
  done
  pass "$(basename "$f"): $# identificadores presentes ($label)"
}
same_file() { # same_file <a> <b> <descrição>
  cmp -s "$1" "$2" || fail "$3: $1 difere de $2"
  pass "$3"
}
record_tools() {
  {
    for t in rustc cargo; do printf '%s  %s\n' "$(shasum -a 256 "$(rustup which "$t")" | cut -d' ' -f1)" "$t ($(rustup which "$t" | sed "s#$HOME#<home>#"))"; done
    printf '%s  %s\n' "$(shasum -a 256 "$(command -v stellar)" | cut -d' ' -f1)" "stellar ($(command -v stellar | sed "s#$HOME#<home>#"))"
  } > "$OUT/tools.sha256"
  pass "ferramentas registradas (tools.sha256)"
}
# finalize_executables: sanitize and deduplicate executables.sha256 (the same
# test binary is invoked by several filters of one immutable tree).
finalize_executables() {
  sanitize "$OUT/executables.sha256"
  LC_ALL=C sort -u "$OUT/executables.sha256" -o "$OUT/executables.sha256"
}

# package_interfaces <dest> <wasm-src> <abi-ref> <version> <task> <status>
# W-01: specs generated from the verified bytes with stdout (data) and stderr
# (log) separated; every JSON parsed; every Rust client checked for the
# generated header; manifest + SHA256SUMS. A package that already exists
# must be regenerated byte for byte, never silently rewritten.
package_interfaces() {
  local dest="$1" src="$2" abi="$3" ver="$4" task="$5" status="$6" n tmp
  tmp="$OUT/package-$ver"
  rm -rf "$tmp"; mkdir -p "$tmp/wasm" "$tmp/spec" "$tmp/abi"
  for n in "${NAMES[@]}"; do
    cp "$src/$n.wasm" "$tmp/wasm/$n.wasm"
    step_out "spec-$ver-$n-json" "$tmp/spec/$n.json" stellar contract info interface --wasm "$tmp/wasm/$n.wasm" --output json-formatted
    python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); assert isinstance(d, list) and d, "spec vazia"' "$tmp/spec/$n.json" \
      || fail "$n.json não é JSON válido"
    step_out "spec-$ver-$n-rust" "$tmp/spec/$n.rs" stellar contract info interface --wasm "$tmp/wasm/$n.wasm" --output rust
    head -1 "$tmp/spec/$n.rs" | grep -qx '#\[soroban_sdk::contractargs(name = "Args")\]' || fail "$n.rs não começa pelo cliente gerado"
    grep -q '^#\[soroban_sdk::contractclient(name = "Client")\]$' "$tmp/spec/$n.rs" || fail "$n.rs sem contractclient"
    cp "$abi/$n.abi" "$tmp/abi/$n.abi"
  done
  python3 -I scripts/lib/package_manifest.py "$tmp" "$ver" "$task" "$status" "$OUT/versions.txt" "$OUT/sources.sha256" \
    || fail "manifest.json do pacote $ver"
  python3 -I -c 'import json,sys; json.load(open(sys.argv[1]))' "$tmp/manifest.json" || fail "manifest.json inválido"
  ( cd "$tmp" && find . -type f ! -name SHA256SUMS ! -name README.md | sed 's#^\./##' | LC_ALL=C sort | xargs shasum -a 256 > SHA256SUMS )
  if [ -d "$dest" ]; then
    local st=0
    diff -r -x README.md "$dest" "$tmp" > "$OUT/package-$ver.diff" || st=$?
    [ "$st" -eq 0 ] || fail "pacote $dest difere da regeneração; ver $OUT/package-$ver.diff"
    pass "pacote $ver regenerado e idêntico ao publicado em $dest ($(wc -l < "$tmp/SHA256SUMS" | tr -d ' ') arquivos)"
  else
    mkdir -p "$(dirname "$dest")"; cp -R "$tmp" "$dest"
    pass "pacote $ver criado em $dest ($(wc -l < "$tmp/SHA256SUMS" | tr -d ' ') arquivos)"
  fi
  rm -rf "$tmp"
}

# --- TASK-005 R3 -------------------------------------------------------------
# git_here <args>: Git restricted to THIS tree. An inherited GIT_DIR,
# GIT_WORK_TREE, GIT_INDEX_FILE or GIT_COMMON_DIR is ignored, and the search
# never climbs above $REPO (GIT_CEILING_DIRECTORIES), so a copy made inside
# another checkout is never attributed that checkout's commit.
git_here() {
  (cd "$REPO" && env -u GIT_DIR -u GIT_WORK_TREE -u GIT_INDEX_FILE -u GIT_COMMON_DIR \
    GIT_CEILING_DIRECTORIES="$(dirname "$REPO")" GIT_OPTIONAL_LOCKS=0 git "$@")
}
# tree_identity: identification lines for versions.txt (review R2 §5.1). Only
# a Git checkout whose top level IS $REPO is identified by its commit, with
# the state of its working tree; anything else is identified by content only
# (sources.sha256), never by another tree's commit.
tree_identity() {
  local top
  top="$(git_here rev-parse --show-toplevel 2>/dev/null || true)"
  if [ -n "$top" ] && [ "$(cd "$top" && pwd -P)" = "$(cd "$REPO" && pwd -P)" ]; then
    echo "tree_source=git-checkout"
    echo "commit_base=$(git_here rev-parse --verify -q HEAD || echo none)"
    echo "branch=$(git_here rev-parse --abbrev-ref HEAD 2>/dev/null || echo none)"
    if [ -z "$(git_here status --porcelain --untracked-files=normal 2>/dev/null)" ]; then
      echo "worktree_state=clean"
    else
      echo "worktree_state=modified (uncommitted changes on top of commit_base)"
    fi
  else
    echo "tree_source=not-a-git-checkout"
    echo "commit_base=none"
    echo "branch=none"
    echo "worktree_state=unknown (identified by sources.sha256 only)"
  fi
}
# check_pinned <manifest> <dir> <prefix> <translated> <check-output>
# Same as `cd <dir> && shasum -a 256 -c <manifest>`, with one exception: a file
# sanitized in TASK-005 R3 is accepted only with its exact sanitized SHA-256,
# and only where the manifest pins its ORIGINAL SHA-256. The map
# ($SANITIZATION_MAP: original, sanitized, repository path = <prefix><path>)
# is distributed; the private originals are not (scripts/verify-sanitization.sh
# checks the correspondence offline when they are available). The historical
# manifest is never rewritten; the translated copy <translated> is kept as
# evidence. Sets PINNED_TRANSLATED to the number of translated lines.
SANITIZATION_MAP="integration-tests/expected/sanitization-r3.map"
check_pinned() {
  local man="$1" dir="$2" pre="$3" tr="$4" chk="$5" st=0
  [ -f "$REPO/$SANITIZATION_MAP" ] || fail "mapa de sanitização ausente: $SANITIZATION_MAP"
  awk -v pre="$pre" '
    FNR == NR { if ($0 !~ /^#/ && NF == 3) m[$1 " " $3] = $2; next }
    { h = substr($0, 1, 64); p = substr($0, 67); k = h " " pre p
      if (k in m) { print m[k] "  " p; n++ } else print }
    END { print n + 0 > "/dev/stderr" }' "$REPO/$SANITIZATION_MAP" "$man" > "$REPO/$tr" 2> "$REPO/$tr.count" \
    || fail "tradução de $man pelo mapa de sanitização"
  PINNED_TRANSLATED="$(cat "$REPO/$tr.count")"; rm -f "$REPO/$tr.count"
  ( cd "$dir" && shasum -a 256 -c "$REPO/$tr" ) > "$REPO/$chk" 2>&1 || st=$?
  return "$st"
}
