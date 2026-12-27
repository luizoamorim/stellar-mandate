# TASK-005 R2: Conjunto candidato para commit reproduzível

Estado: **candidato pronto para revisão** (25/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`.

Entrada: `<parecer:TASK-005-R1-final>`, SHA-256 `78cbdbeb4b8c4468747fa94cb0f9709eb4f36cd68291740571203887fceda897`. Vereditos:
- TASK-004_FINAL: PASS;
- V2_PACKAGE_FINAL: PASS;
- TASK-005_R1: PASS_WITH_CONDITIONS;
- CONTRACT_COMMIT_READINESS: BLOCKED, por F-01.

Escopo autorizado: F-01 e F-02, a documentação de F-03 e a preparação do conjunto candidato. Restrições cumpridas:
- nenhum `git add`, commit, push ou merge;
- contratos, ABI, Wasm e dependências inalterados;
- sem rede e sem acesso a outros projetos ou worktrees;
- frontend e infraestrutura intocados.

## 1. Resumo

| Item | Resultado |
|---|---|
| F-01 (MEDIUM) | **Corrigido.** Os 26 logs exigidos foram varridos antes da inclusão (§2) e são adequados para distribuição. O `.gitignore` ganhou 26 exceções específicas; os outros 105 `.log` continuam ignorados. Nenhum byte histórico foi alterado. |
| F-02 (LOW) | **Corrigido.** SHA de entrada, contagens (16 novos, 43 por modo, histórico à parte), caminhos atuais com o histórico separado e ordem das oito transições do S5 (§4). |
| F-03 (LOW, laboratório) | **Documentado e encaminhado**: `docs/TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md`. Nenhuma infraestrutura de rede nesta árvore. |
| Validação | Conjunto materializado num diretório vazio, só com o que entraria no Git: **76/76**, e `reproduce-task-002.sh`, `run-task-004-on-reconstructed.sh` e `build-and-test-task-005.sh` com **saída 0** (§5). |
| Pacotes | v1: `SHA256SUMS` `57e11ff2…7966`, 17/17. v2: `3cd365e5…e81c`, 17/17, congelado e não tocado. |
| Pendente para a coordenação | Caminhos locais e a menção a outro projeto privado em arquivos históricos (§3); a observação sobre o `GIT_DIR` (§5.1). |

## 2. F-01: inclusão seletiva dos 26 logs

**Lista.** São exatamente os 26 `.log` de `integration-tests/expected/preserved-task-005.sha256`. A lista coincide com o anexo do parecer, e todos eram ignorados pela regra `*.log`.

**Varredura antes da inclusão** (`evidence/task-005-r2/privacy-scan.txt`, só contagens; nenhum conteúdo reproduzido). Os 26 arquivos somam 232 934 bytes e 2 840 linhas.

| Categoria | Ocorrências |
|---|---:|
| Caminhos absolutos (`/Users/`, `/home/`, `/private/`, `/var/folders`, `/opt/`, `/tmp/`) | 0 |
| Nome de usuário ou dados pessoais | 0 |
| E-mails | 0 |
| Referências a outros projetos privados | 0 |
| Chaves secretas Stellar (`S…`) | 0 |
| Chaves e tokens de serviço (PEM, SSH, AWS, GitHub, API) | 0 |
| Palavras sensíveis (secret, password, mnemonic, api key, bearer) | 0 |
| URLs | 0 |
| Hostname da máquina | 0 |
| Marcadores sanitizados `<home>` | 28, todos `<home>/.cargo/registry` (cache genérico do Cargo) |
| Marcadores `<repo>` | 40 (caminhos relativos do repositório e da raiz de execução) |
| Endereços de contrato `C…` do host de teste local | 78 (endereços determinísticos do laboratório, sem valor fora dele) |

Esses dados são necessários à reprodução: são a evidência revisada da TASK-005, exigida byte a byte pelo manifesto de 76 itens.

**Decisão.** Os logs são adequados para distribuição. O `.gitignore` ganhou um bloco comentado com 26 linhas `!/evidence/task-005/logs/<arquivo>`, uma por arquivo, sem curinga. Verificações:
- `git check-ignore` libera exatamente os 26;
- 105 de 131 `.log` da árvore continuam ignorados;
- `git ls-files --others --exclude-standard` passa a listar 26 `.log`, e só esses.

Nenhum `git add -f` foi usado.

## 3. Varredura complementar do conjunto inteiro (decisão da coordenação)

Fora dos 26 logs, a varredura do conjunto candidato encontrou:
- **Caminho absoluto com o nome do usuário local** em 7 arquivos, 12 ocorrências no total:
  - `docs/TASK-002-DESIGN.md`: 1, um caminho de rascunho. É documento histórico, com hash fixado pelo `reproduce-task-002.sh`.
  - `evidence/task-004/summary.txt`: 1. É evidência congelada da TASK-004.
  - `commands.txt` de cinco execuções. O de `evidence/task-005/` está fixado no manifesto de 76.
  - Causa: `scripts/lib/evidence.sh` registra os argumentos dos comandos sem sanitizá-los.
- **Menção ao nome de outro projeto privado**, só como enunciado da restrição de acesso, em 4 documentos. Um deles, `docs/TASK-002-PHASE2-REPORT.md`, tem hash fixado.

Nenhum desses arquivos foi alterado: mudá-los modificaria bytes históricos ou exigiria mudança de script, fora do escopo desta rodada. Opções para decisão:
1. **Aceitar** como estão. O caminho revela só o nome de usuário local e a estrutura de diretórios. A menção não traz informação interna.
2. **Autorizar a sanitização**:
   - corrigir o registro de comandos em `evidence.sh`;
   - regenerar as evidências R1 afetadas;
   - para os históricos fixados (`evidence/task-005/commands.txt`, `docs/TASK-002-DESIGN.md`, `docs/TASK-002-PHASE2-REPORT.md`), publicar versões sanitizadas como **novos** arquivos, com errata e novos hashes revisados, mantendo os originais fora da distribuição. Isso muda os manifestos fixados e exige revisão.

## 4. F-02: documentação

| Divergência (parecer §3) | Correção |
|---|---|
| SHA do relatório de entrada em `docs/TASK-005-R1-REMEDIATION.md` | `bd8530c1…0621` no lugar de `402e9576…9b5c` (que é da rodada 002/004), com errata. |
| `README.md`: 13 novos e 40 combinados | 27 + 16 = **43 cenários por modo**. O histórico SCH-03 aparece como comando separado. |
| Caminhos de patch e evidências em `docs/TASK-005-IMPLEMENTATION.md` §6 e §9 | `evidence/task-005-r1/task004-to-task005.diff` (19 arquivos) e `evidence/task-005-r1/`, mais o comando `run-task-004-on-reconstructed.sh`. As versões históricas (`evidence/task-005/`, diff de 16 arquivos) aparecem separadas, como históricas. O mesmo foi feito em `docs/TASK-004-REMEDIATION.md` e no diff de ABI de `docs/TASK-005-CONTRACT-INTERFACES.md`. |
| Ordem das transições do S5 no resumo da R1 | Tabela com as oito transições na ordem do fluxo: issued 1, issued 2, executed 1 (120), executed 2 (150), executed 1 (80), executed 2 (50), issued 3, revoked 2. Errata registrada. |

## 5. Validação do conjunto candidato

1. A lista é `git ls-files --cached --others --exclude-standard` restrita aos arquivos existentes: **366 arquivos**.
   - As 3 entradas rastreadas ausentes (`src/lib.rs`, `src/signed.rs`, `src/tests.rs`) são **remoções**: o conteúdo foi movido para `reference/task-002-native/src/` na TASK-004.
2. Materialização por `tar -T` num diretório temporário **vazio**: 366 arquivos, sem `.git`, sem `target`, sem arquivos ignorados. A lista materializada é igual à candidata. O `GIT_DIR` apontou para o repositório só para leitura (`rev-parse`, `git show 97a9c6a`).
3. **Antes de qualquer execução**: `preserved-task-005.sha256` 76/76, com os 26 logs presentes.
4. Execuções em sequência, cada uma na sua raiz nova e offline (disco livre: 8,9, 7,9 e 7,9 GiB):

| Script | Saída |
|---|---|
| `scripts/reproduce-task-002.sh` | **0**: referência 51/51, filtros 16/6/35, `results.txt` = `1d34825a…`, spike normalizado igual, árvore histórica 41/41, 32 itens preservados |
| `scripts/run-task-004-on-reconstructed.sh` | **0**: 45/45 fontes reconstruídas; script completo da TASK-004; 9 arquivos de resultado idênticos aos oficiais |
| `scripts/build-and-test-task-005.sh` | **0**: 76/76; v1 recompilado = pacote v1; v2 regenerado idêntico; 51 + 27×2 + 16×2 + 1; ABI 3/3; clientes 2/2; recursos 2/2; paridade em 90 linhas |

5. **Depois das execuções.** Só os metadados de execução mudaram na cópia:
   - `commands.txt`, `executables.sha256`, `run-manifest.txt` e `summary.txt`;
   - a linha de duração do spike bruto;
   - o `versions.txt` interno da TASK-004.

   Os resultados ficaram idênticos aos da árvore: `results.txt` da TASK-002, spike normalizado, `results-*.txt` e `artifacts.txt` da TASK-005 R1, e `results-native.txt` da TASK-004 reconstruída. Nenhum arquivo fora de `evidence/*-r1/` mudou. O diretório temporário foi removido.
6. **Integridade dos pacotes** na árvore: v1 17/17 (`57e11ff2…`), v2 17/17 (`3cd365e5…`). `dist/mandate-interfaces/v2/` não foi modificado.

Registro: `evidence/task-005-r2/validation.txt`.

### 5.1 Observação

`scripts/run-task-004-on-reconstructed.sh` fixa `GIT_DIR="$REPO/.git"` e ignora um `GIT_DIR` herdado. Na cópia sem `.git`, o `versions.txt` da execução interna saiu com `commit_base` e `branch` vazios. Nenhuma verificação depende desses campos. Num checkout de um commit, `.git` existe e o problema não aparece. A correção seria uma linha (`GIT_DIR="${GIT_DIR:-$REPO/.git}"`); não foi aplicada porque está fora do escopo autorizado.

O parecer sugere ainda uma leitura explícita de allowance igual a zero no S5, antes da reposição. Também é mudança de teste, fora desta rodada.

## 6. Composição do candidato

| | Arquivos |
|---|---:|
| Novos (não rastreados no HEAD) | 353 |
| Modificados (`.gitignore`, `Cargo.lock`, `Cargo.toml`, `README.md`) | 4 |
| Inalterados (já rastreados: `results.txt`, `web/*`) | 9 |
| **Total materializado e validado** | **366** (4 516 585 bytes; novos e modificados: 2 637 491) |
| Removidos do índice | 3 (`src/lib.rs`, `src/signed.rs`, `src/tests.rs`) |
| **Acréscimos desta entrega, depois da validação** | 7: este relatório e `evidence/task-005-r2/{validated-set.sha256, candidate.sha256, deleted-files.txt, excluded-files.txt, privacy-scan.txt, validation.txt}`. Nenhum é insumo de script. |

Arquivos:
- `evidence/task-005-r2/validated-set.sha256`: SHA-256 dos 366 arquivos exatamente como validados.
- `evidence/task-005-r2/candidate.sha256`: manifesto **final** do candidato, os 366 mais estes acréscimos, exceto ele mesmo.
- `evidence/task-005-r2/deleted-files.txt`: as 3 remoções.
- `evidence/task-005-r2/excluded-files.txt`: os 133 arquivos ignorados que ficam fora. São 105 `.log` de outras execuções e 28 de `test_snapshots/`, que o `.gitignore` exclui.

## 7. Proposta de mensagem de commit

Não executado. Fica como proposta para quando houver autorização.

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
- Reproducible evidence: isolated offline scripts (reproduce-task-002.sh,
  run-task-004-on-reconstructed.sh, build-and-test-task-005.sh); 26
  historical TASK-005 logs distributed via explicit .gitignore exceptions.
- Local host only: no Testnet, deployment or network validation.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
```

Depois de um commit autorizado:
1. registrar o SHA completo e o da árvore;
2. repetir os três scripts num checkout limpo desse SHA;
3. conferir os digests da §5.

## 8. Arquivos alterados nesta rodada

- `.gitignore`: 26 exceções.
- `README.md`: contagens.
- `docs/TASK-005-R1-REMEDIATION.md`: SHA de entrada e ordem do S5, com errata.
- `docs/TASK-005-IMPLEMENTATION.md`: caminhos atuais e históricos.
- `docs/TASK-004-REMEDIATION.md`: caminho do patch.
- `docs/TASK-005-CONTRACT-INTERFACES.md`: diff de ABI e link do F-03.
- Novos: `docs/TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md`, este relatório e `evidence/task-005-r2/`.

Contratos, crates, Wasm, ABI, pacotes, scripts, testes e dependências não foram alterados.
