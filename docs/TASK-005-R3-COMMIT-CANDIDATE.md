# TASK-005 R3: candidato final sanitizado para commit

Estado: **pronto para revisão** (26/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`. Nenhum `git add`, commit, push ou merge foi executado. Também não houve RPC, Testnet nem acesso a outros projetos ou worktrees. Frontend (`web/`) e infraestrutura não foram tocados.

Decisão de entrada: preparar uma versão sanitizada e distribuível do conjunto candidato da R2 (`docs/TASK-005-R2-COMMIT-CANDIDATE.md`).

## 1. Resumo

| Objetivo | Resultado |
|---|---|
| 1. Preservação histórica | Os 20 originais e as 21 regras ficam num diretório privado: fora de qualquer repositório, com permissões `700`/`600`, não distribuído. Os hashes e a correspondência original↔sanitizado estão em `integration-tests/expected/sanitization-r3.map` e em `docs/TASK-005-R3-SANITIZATION.md` §1 e §3. |
| 2. Sanitização | 20 arquivos (11 documentos, 6 evidências e 3 READMEs de pacote/referência), com 49 substituições por 20 das 21 regras (a A3 é reserva e não teve ocorrência). Removidos: caminhos pessoais, nome de usuário, sessão local, nomes de organizações e projetos externos, nome próprio de terceiro, nomes de arquivo de pareceres privados e rótulos internos de agentes. Nenhum resultado, teste, contrato, ABI, Wasm, pacote ou dependência mudou. |
| 3. Reprodução | O tratamento de `GIT_DIR` foi corrigido. Os scripts não precisam mais do histórico Git. Numa cópia vazia, sem `.git`, os três scripts terminam com **saída 0** e resultados idênticos aos revisados. |
| 4. Checklist | §2 a §8 abaixo. |

## 2. O que mudou nesta rodada

**Sanitização** (detalhes em `docs/TASK-005-R3-SANITIZATION.md`):
- os 20 arquivos listados no mapa;
- novos: `scripts/lib/sanitize_apply.py`, o aplicador determinístico (sem literais privados), e `scripts/verify-sanitization.sh`, o verificador offline da correspondência com os originais privados;
- novo: `integration-tests/expected/sanitization-r3.map`, com SHA-256 original, SHA-256 sanitizado, caminho e o SHA-256 das regras.

**Scripts:**
- `scripts/lib/evidence.sh`:
  - `record_cmd` registra comandos com os marcadores `<repo>`/`<home>`;
  - `tree_identity` e `git_here` (§3);
  - `check_pinned` confere manifestos históricos pelo mapa;
  - `record_tools` sanitiza também o caminho do `stellar`.
- `scripts/reproduce-task-002.sh`:
  - identifica a árvore com `tree_identity`;
  - confere as três verificações fixadas com `check_pinned`;
  - usa a base A0 de `reference/base-97a9c6a/src/lib.rs`, uma cópia fixada com SHA-256 `53314168…` e blob Git `85363a1f…`. Quando a árvore é um checkout com o objeto `97a9c6a`, compara a cópia com ele.
- `scripts/build-and-test-task-005.sh`: `tree_identity`; o manifesto de 76 itens é conferido com `check_pinned`.
- `scripts/run-task-004-on-reconstructed.sh`:
  - a execução interna roda com Git confinado à árvore reconstruída;
  - grava `tree-identity.txt`;
  - sanitiza o `commands.txt` interno;
  - exige `commit_base` vazio na árvore reconstruída.
- `evidence/task-005-r1/task004-to-task005.diff` foi regenerado: 23 arquivos, `f311451f…`. A versão R1, `c2c62f62…`, está preservada.

**Novos:**
- `reference/base-97a9c6a/` (base A0 e README);
- `docs/TASK-005-R3-SANITIZATION.md` e este relatório;
- `evidence/task-005-r3/` (§4 e §5).

**Editado:** `README.md`, com a reprodução sem Git, a nota de sanitização e o layout.

**Inalterados:**
- contratos, `crates/`, testes, Wasm, ABI, `dist/` (os pacotes v1 e v2; só o README de pacote, fora do `SHA256SUMS`, foi sanitizado), `Cargo.toml`/`Cargo.lock` e dependências;
- `.gitignore`: as 26 exceções da R2, sem mudança;
- `scripts/build-and-test-task-004.sh`, válido só para as fontes da TASK-004;
- `web/`.

## 3. Correção do `GIT_DIR` (R2 §5.1)

Antes, a árvore TASK-004 reconstruída rodava com `GIT_DIR=<repo>/.git` e herdava o commit `97a9c6a` e o branch. Esse mesmo commit seria atribuído a qualquer cópia criada dentro de um checkout. Agora:
- `git_here` ignora `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` e `GIT_COMMON_DIR` herdados. A busca nunca sobe acima da raiz da árvore (`GIT_CEILING_DIRECTORIES`).
- `tree_identity` só registra commit e branch quando a raiz do checkout **é** a árvore, e acrescenta o estado: `worktree_state=clean`, ou `modified` com mudanças não commitadas. Fora disso, registra `tree_source=not-a-git-checkout` e `commit_base=none`, e a árvore fica identificada só pelo conteúdo (`sources.sha256`).
- Na reconstrução da TASK-004, o `versions.txt` interno sai com `commit_base` vazio, e o script falha se algum commit for atribuído a essa árvore.

Testes:

| Caso | Resultado |
|---|---|
| Cópia sem `.git` | `not-a-git-checkout` |
| `GIT_DIR` herdado apontando para o repositório | ignorado, `not-a-git-checkout` |
| Cópia aninhada dentro do checkout | `not-a-git-checkout` (o `git rev-parse` puro atribuiria `97a9c6a`) |
| Árvore de trabalho atual | `git-checkout`, `97a9c6a`, `modified` |

## 4. Inventário, manifesto e exclusões

| Arquivo | Conteúdo |
|---|---|
| `evidence/task-005-r3/inventory.txt` | Cada arquivo do candidato com estado em relação ao HEAD (`A` novo, `M` modificado, `=` inalterado), bytes e caminho. |
| `evidence/task-005-r3/candidate.sha256` | SHA-256 de todos os arquivos do candidato, exceto ele mesmo. |
| `evidence/task-005-r3/deleted-files.txt` | As 3 remoções do índice: `src/lib.rs`, `src/signed.rs`, `src/tests.rs`. O conteúdo está em `reference/task-002-native/src/` e `reference/base-97a9c6a/src/lib.rs`. |
| `evidence/task-005-r3/excluded-files.txt` | Os 133 arquivos ignorados que ficam fora: 105 `.log` de outras execuções e 28 de `test_snapshots/`. `target/` também fica fora. |

O conjunto é exatamente `git ls-files --cached --others --exclude-standard`, restrito aos arquivos existentes. Os 4 modificados são `.gitignore`, `Cargo.lock`, `Cargo.toml` e `README.md`; os 9 inalterados são `results.txt` e `web/*`.

**Varredura final** do conjunto inteiro, nas mesmas categorias da R2 e nas novas (sessão local, pareceres privados, rótulos de agentes, nome de terceiro, worktrees): **zero ocorrências**. Os únicos acertos são benignos:
- o trailer `noreply@anthropic.com` da proposta de commit (R2 e §7);
- a palavra "worktree" em prosa e em nomes de campo/variáveis (`worktree_state`, `GIT_WORK_TREE`);
- a lista genérica de padrões de varredura do relatório R2 (`/Users/`, sem nome de usuário).

## 5. Integridade das evidências históricas

| Verificação | Resultado |
|---|---|
| Pacote v1 `SHA256SUMS` | 17/17, digest `57e11ff2a0d3336836e22a036cd9b1622b100cc44c00bfd2f54720b9090f7966` |
| Pacote v2 `SHA256SUMS` | 17/17, digest **`3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c`** (inalterado) |
| `preserved-task-005.sha256` (76) | 76/76 com `check_pinned` (1 pelo mapa). Com `shasum` puro: 75/76, e o 76º é o `commands.txt` sanitizado. Com o manifesto traduzido de `evidence/task-005-r3/manifests/`: 76/76. |
| Lista preservada da TASK-002 (32) | 32/32 (4 pelo mapa) |
| `reference/task-002-native/MANIFEST.sha256` (19) | 19/19 (1 pelo mapa) |
| Árvore revisada da Fase 2 (41) | 41/41 (4 pelo mapa) |
| `evidence/historical/SHA256SUMS` | OK (sem sanitização) |
| Fontes da TASK-004 (`evidence/task-004-r1/sources.sha256`) | 45/45 reconstruídas por `patch -R` |
| Correspondência com os originais privados (`verify-sanitization.sh`) | 20/20 |

Nenhum manifesto histórico foi reescrito.

## 6. Reprodução limpa

**Execução A**, sobre 378 arquivos (o conjunto antes destes documentos de entrega e dos manifestos da R3), registrada em `evidence/task-005-r3/clean-run-A.txt`:
- materialização num diretório vazio, sem `.git` e sem arquivos ignorados;
- `reproduce-task-002.sh`, `run-task-004-on-reconstructed.sh` e `build-and-test-task-005.sh`: **saída 0** nos três;
- todos os resultados idênticos (`cmp`) aos da árvore;
- os hashes dos executáveis de teste também são idênticos;
- os 4 manifestos traduzidos gerados pela execução são iguais aos de `evidence/task-005-r3/manifests/`;
- varredura das 247 saídas da cópia, logs incluídos: zero ocorrências sensíveis.

**Execução B**, sobre o conjunto final, este relatório incluído: materializada e executada integralmente depois da escrita final. Seu registro não entra no conjunto, porque mudaria o conjunto validado; ele vai no relatório de entrega ao coordenador. O conjunto final é identificado por `candidate.sha256`.

As execuções reescrevem, na cópia, os metadados de `evidence/task-002-r1/` e `evidence/task-005-r1/`:
- commands, executables, run-manifest, summary, versions;
- `sources.*`, `package-readmes`;
- a duração do spike.

Os resultados não mudam. Os arquivos dessas pastas na entrega são os da execução R1, com os `commands.txt` sanitizados pelo mapa.

## 7. Proposta de mensagem de commit

Não executado.

```text
Add Mandate four-contract Wasm implementation with Gate events (TASK-002..005)

- TASK-002: A9-H Gate/Executor (native reference frozen in
  reference/task-002-native, MANIFEST.sha256); remediation F2-01..F2-05.
- TASK-004: four independent Soroban contracts (mandate-gate, executor,
  rwa-token, demo-identity) and mandate-interfaces; deterministic
  deployment; native and Wasm suites; interface package v1 (dist/).
- TASK-005: Gate events mandate_issued / mandate_revoked /
  mandate_executed (schema v=1, minimal data); eligibility vs delegated
  authorization; single-holder scenario; interface package v2 (approved,
  SHA256SUMS 3cd365e5...e81c).
- Reproducible, self-contained evidence: offline scripts with a new build
  root per run (reproduce-task-002.sh, run-task-004-on-reconstructed.sh,
  build-and-test-task-005.sh); no Git history required; a tree is never
  attributed another tree's commit.
- Distribution sanitized (R3): local paths, external names and private
  review file names replaced by neutral markers; pinned manifests kept as
  reviewed and checked through integration-tests/expected/sanitization-r3.map.
- Local host only: no Testnet, deployment or network validation.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

Depois de um commit autorizado:
1. registrar o SHA do commit e o da árvore;
2. num checkout limpo desse SHA, rodar os três scripts. O `versions.txt` deve dizer `git-checkout`, o novo SHA e `clean` no início;
3. conferir os digests da §5 e `candidate.sha256`. O commit deve conter exatamente o inventário, mais as 3 remoções.

## 8. Limitações restantes

- **Originais privados.** A versão distribuível não reproduz byte a byte os 20 originais. Os manifestos históricos que os fixam só fecham pelo mapa. A prova da correspondência exige o diretório privado (`verify-sanitization.sh`).
- **Evidências R1 históricas:**
  - o `versions.txt` interno da reconstrução R1 ainda atribui `97a9c6a` à árvore reconstruída (o defeito corrigido aqui);
  - os documentos R1 e R2 citam o diff de 19 arquivos;
  - `package-readmes.sha256` da R1 tem os hashes pré-sanitização.

  Nada disso foi reeditado; as erratas estão em `docs/TASK-005-R3-SANITIZATION.md` §6.
- **Manifestos R2.** `evidence/task-005-r2/` descreve o conjunto antes da sanitização e foi substituído pela R3.
- **Rótulos de agentes.** Foram neutralizados (regras E/G) por serem metadado interno. Se a coordenação preferir mantê-los como proveniência, basta remover essas regras e regenerar. O mapa e os manifestos traduzidos mudam de acordo.
- **Ambiente.** A reprodução exige Rust 1.100.1 com `wasm32v1-none`, stellar-cli 28.1.0 e o cache Cargo com as dependências travadas, porque roda offline.
- **Escopo:**
  - os limites do indexador de laboratório seguem encaminhados à TASK-007 (`docs/TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md`);
  - a leitura explícita de allowance igual a zero no S5, sugerida no parecer R1, não foi implementada (fora do escopo autorizado);
  - não houve validação em rede.
