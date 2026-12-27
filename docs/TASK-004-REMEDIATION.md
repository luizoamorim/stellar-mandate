# TASK-004: Remediação da revisão independente (W-01 a W-05)

Estado: **remediação concluída** (24/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`. Entrada: `<parecer:TASK-002-004>`, que encerrou a TASK-002 e deu PASS_WITH_CONDITIONS à TASK-004.

Tudo local e offline:
- sem RPC, deploy, financiamento, commit ou push;
- `web/` e a infraestrutura da TASK-007 intocados;
- a referência congelada `reference/task-002-native/` está preservada (MANIFEST conferido).

> A remediação foi executada sobre as fontes da TASK-004, antes dos eventos da TASK-005. As evidências oficiais estão em `evidence/task-004-r1/`. Depois da TASK-005, essas fontes são reconstruídas a partir da árvore atual com `patch -R -E -p1 evidence/task-005-r1/task004-to-task005.diff` (árvore R1; o diff de `evidence/task-005/` corresponde à árvore TASK-005 anterior à R1). O `scripts/build-and-test-task-005.sh` faz isso a cada execução: confere os 45 arquivos contra `evidence/task-004-r1/sources.sha256` e recompila os Wasm v1, que precisam ser idênticos ao pacote v1.

## 1. Resumo

| Achado | Severidade | Situação | Evidência |
|---|---|---|---|
| W-01: pacote de interface não consumível | MEDIUM | **Corrigido** | `dist/mandate-interfaces/v1/`: 4 JSON validados, 4 clientes Rust compilados e exercitados, ABI canônica, `manifest.json` e `SHA256SUMS` |
| W-02: origem dependente de diretório limpo | MEDIUM | **Corrigido** | raiz de compilação nova por execução, subdiretórios por etapa, executáveis e ferramentas com hash |
| W-03: documentação além da cobertura automática | LOW | **Corrigido** | ABI completa contra referência; INIT-03 com argumentos válidos; criações negativas sem resíduo; SP-8b com trace e ledger; AUTH-10 isolando o nonce; INIT-02 com as seis coincidências em Wasm; documentação restrita |
| W-04: reconstrução histórica parcial | LOW | **Corrigido** | 41/41 arquivos reconstruídos, versões históricas preservadas e afirmação corrigida |
| W-05: precisão das interfaces e da comparação | LOW | **Corrigido** | `ctx` e códigos de erro na documentação; diff T18 fixado em arquivo; hash normalizado do spike |

Resultado da execução oficial (`scripts/build-and-test-task-004.sh`, saída 0, `evidence/task-004-r1/`):
- **Build:** duas compilações Wasm em targets novos, iguais entre si e iguais byte a byte aos artefatos revisados.
- **Pacote v1:** criado e depois regenerado byte a byte.
- **Suíte TASK-002 portada:** 51/51 (phase2 35/35), com diferença exatamente nas 3 linhas T18 fixadas.
- **TASK-004:** 27/27 nativos e 27/27 Wasm.
- **Testes de pacote:** ABI 2/2, clientes gerados 1/1, custos 1/1.
- **Paridade:** 148 linhas ROW nativas iguais às Wasm.

Vários resultados coincidem byte a byte com a reprodução independente do revisor (Anexo C do parecer):
- `artifacts.txt` `a43584d8…`;
- `costs.txt` `77edef07…`;
- `task002-ported-results.txt` `ac82dc1c…`;
- o executável de teste da biblioteca de integração `25073d5f…`;
- o executável da referência TASK-002 `37027b05…`.

## 2. W-01: pacote de interface limpo

- **Separação de saídas.** `scripts/lib/evidence.sh` (`step_out`) grava o stdout do `stellar contract info interface` no arquivo de dados e o stderr em `logs/<etapa>.stderr.log`. A mensagem "Loading contract spec from file…" fica só no log.
- **JSON.** Cada `spec/*.json` é carregado com `python3 -I` (`json.load`, lista não vazia). Uma falha encerra o script.
- **Rust.** Cada `spec/*.rs` precisa começar pelo cabeçalho gerado (`contractargs`) e conter `contractclient`. Além disso, `integration-tests/tests/generated_clients.rs` inclui os quatro clientes gerados com `include!`, **compila-os** e os usa contra os Wasm do próprio pacote:
  - views (`config`, `grant`, `balance`, `allowance`, `admin`, `is_eligible`, `symbol`, `decimals`);
  - um erro tipado decodificado com o enum gerado (`GateError::UnknownMandate`);
  - um `execute` autorizado pelo agente pelo cliente gerado do Executor, conferido com `state(1)`.
- **Pacote versionado.** `dist/mandate-interfaces/v1/` contém:
  - `wasm/` (bytes revisados);
  - `spec/*.json` e `spec/*.rs`;
  - `abi/*.abi` (ABI canônica);
  - `manifest.json`, determinístico (sem data nem caminho de execução), com hashes, funções, erros, eventos, construtores, salts, ordem de implantação, ferramentas e fontes dos contratos;
  - `SHA256SUMS`.

  Um pacote existente nunca é reescrito: o script o regenera numa área temporária e exige igualdade com `diff -r`.
- Os `evidence/task-004/spec/*` originais continuam como evidência histórica e estão marcados como não consumíveis na documentação.

## 3. W-02: origem dos executáveis

Biblioteca comum: `scripts/lib/evidence.sh`, usada pelos três scripts.

- **Ambiente offline:** `CARGO_NET_OFFLINE=true` (o Cargo falha em vez de baixar), `CARGO_INCREMENTAL=0`, `STELLAR_DISABLE_UPDATE_CHECK=true` (sem consulta de atualização do CLI). `CARGO_TARGET_DIR` e `CARGO_BUILD_TARGET_DIR` herdados são descartados.
- **Raiz de compilação nova** por execução: `target/runs/<tarefa>-<UTC>-<pid>-<aleatório>`. O script falha se o caminho já existir.
- **Subdiretórios próprios:**
  - TASK-002: `ref` e `spike`;
  - TASK-004: `wasm-a`, `wasm-b` e `tests`;
  - TASK-005: os mesmos, mais `wasm-v1` para a recompilação v1.
- **Recompilação comprovada.** Os dois logs de build Wasm precisam conter `Compiling` para os quatro crates.
- **Registro.** `commands.txt` guarda cada comando, com diretório e target. `executables.sha256` guarda o hash de cada executável que o cargo relata como `Running`, sem duplicatas. `tools.sha256` guarda o hash de `rustc`, `cargo` e `stellar`. `run-manifest.txt` liga resultados, fontes, executáveis, ferramentas e pacote.
- **Limpeza da raiz.** Cada raiz ocupa vários GB e é removida ao final, depois do registro dos hashes; `MANDATE_KEEP_RUN=1` a preserva. Isso foi necessário porque o disco desta máquina chegou a 100 % durante a remediação. Liberei espaço removendo apenas os diretórios de build que eu tinha gerado: `target/`, os targets da referência e do spike e cópias de rascunho.
- **Resultado.** A origem já não depende do mtime de uma árvore local. A verificação pode ser repetida em CI com os mesmos comandos.

## 4. W-03: controles complementares

| Ponto do parecer | Controle permanente |
|---|---|
| A ABI não fixava tipos, argumentos, eventos e códigos | `harness::abi_canonical` renderiza toda a spec (funções com argumentos e retornos, structs com campos, uniões, enums, erros com códigos e eventos com tópicos, parâmetros e formato) e `tests/abi.rs` compara com `integration-tests/abi/v1/*.abi`: 17, 3, 22 e 7 entradas, as mesmas contagens do parecer. |
| INIT-03 chamava construtores sem argumentos e aceitava qualquer falha | Os 4 construtores são reinvocados com **argumentos válidos**, por `with`, nos dois modos. A causa exigida é `Error(Context, InvalidAction)`, com snapshot e ledger integrais preservados. |
| Criações negativas fora de `with` | `Demo::create` exige, em toda falha, **instância ausente** no endereço previsto e **ledger inalterado**. No modo nativo, tolera-se só a entrada `ContractCode` de marcação que o `register_at` do testutils grava antes do construtor e não desfaz; isso foi observado e está documentado no código. |
| INIT-02 repetia em Wasm 2 das 6 coincidências | As 6 coincidências de papéis do Gate, nos dois modos. |
| SP-8b sem trace e ledger integral | Exige `-> nova, __check_auth`, `<- __check_auth` e `<- execute` dentro da sub-chamada que falha, raiz `Ok(false)` e ledger integral igual. |
| AUTH-10 não isolava o nonce do host | Nova linha: sequência correta (1) com o **nonce de credencial já consumido** dá `Auth(nova)`; o controle com nonce novo dá Ok. |
| Controle pareado por negativa | A afirmação foi restrita na documentação: os controles positivos são compartilhados por cenário. |

## 5. W-04: reconstrução histórica

- `evidence/historical/task-002-phase2/` guarda o `README.md` (`130be400…`) e o `scripts/reproduce-task-002.sh` (`de55c33f…`) da Fase 2. Foram recuperados byte a byte e os hashes conferem com o parecer da Fase 2.
- `evidence/historical/task-004-reviewed/` guarda o `README.md` (`19251314…`), o `reproduce-task-002.sh` (`ca35f99e…`) e o `build-and-test-task-004.sh` (`ab8ac898…`) revisados nesta rodada, idênticos ao Anexo C.
- `evidence/historical/SHA256SUMS` lista os cinco.
- O `scripts/reproduce-task-002.sh` reconstrói os **41/41** arquivos da árvore revisada da Fase 2 a cada execução (33 diretos, 6 por `patch -R`, 2 históricos) e confere com `reviewed-tree.sha256`.
- `docs/TASK-002-REMEDIATION.md` §3 foi corrigido, com errata.

## 6. W-05: precisão

- `docs/TASK-004-CONTRACT-INTERFACES.md` foi corrigido.
  - `ctx` é `None` depois de uma execução **bem-sucedida** daquele par. Depois de uma rejeição, o resíduo anterior é restaurado (T16).
  - Um código de contrato só se interpreta com o emissor (`#1` = `GateError::WrongToken` ou `IdentityError::NotEligible`).
  - Os erros de biblioteca presentes na spec não indicam caminho público.
- **Comparação da suíte portada.** Agora é feita byte a byte com `integration-tests/expected/task002-ported-vs-reference.v1.diff`, que contém só as 3 linhas T18 verificadas. Antes, qualquer diferença em linhas T18 era aceita.
- **Spike.** O `run-manifest.txt` da TASK-002 registra o hash bruto (que varia com a duração) e o hash normalizado sem a linha de duração (`spike-rerun-normalized.txt`).

## 7. TASK-002 (encerrada) reexecutada no novo formato

`scripts/reproduce-task-002.sh` gera `evidence/task-002-r1/` numa raiz nova:
- 51/51, original16 16/16, signed6 6/6, phase2 35/35;
- `results.txt` **idêntico** ao revisado (`1d34825a…`);
- spike 16/16, igual ao histórico normalizado;
- A0 idêntico;
- 32 evidências preservadas, inclusive a remediação revisada e os históricos;
- árvore revisada 41/41.

## 8. Arquivos

- Novos:
  - `scripts/lib/evidence.sh`, `scripts/lib/package_manifest.py`;
  - `dist/mandate-interfaces/{README.md,v1/}`;
  - `integration-tests/abi/v1/`, `integration-tests/expected/task002-ported-vs-reference.v1.diff`, `integration-tests/tests/generated_clients.rs`;
  - `evidence/historical/`, `evidence/task-002-r1/`, `evidence/task-004-r1/`.
- Reescritos: `scripts/reproduce-task-002.sh`, `scripts/build-and-test-task-004.sh`.
- Alterados: `integration-tests/src/harness.rs` (criação com rollback, ABI canônica, diretório de artefatos por demo, nonce explícito) e `integration-tests/tests/{abi,initialization,authorization,journeys}.rs`.
- Corrigidos com errata: `docs/TASK-002-REMEDIATION.md`, `docs/TASK-004-IMPLEMENTATION.md`, `docs/TASK-004-CONTRACT-INTERFACES.md`.
- Preservados: `reference/task-002-native/` (MANIFEST), `evidence/task-002-phase2/`, `evidence/task-002-remediation/`, `evidence/task-004/` (inclusive os specs históricos), `spikes/` e `docs/TASK-002-{DESIGN,DESIGN-ADDENDUM,SPIKE-REPORT,PHASE2-REPORT}.md`.

Os contratos não foram alterados na remediação; os quatro Wasm são os revisados.
