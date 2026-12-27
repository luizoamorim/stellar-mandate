# TASK-002: Remediação da revisão independente da Fase 2

Estado: **remediação concluída** (24/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`.

Entrada: parecer do revisor independente `PASS_WITH_CONDITIONS`, arquivo `<parecer:TASK-002-fase-2>` (SHA-256 `25bddbfa8a277e5f6a3bc42c5cd8ce8747b9c8c89f0f05bbc416c3104ecd8894`). Foram tratados os cinco achados F2-01 a F2-05, exatamente como o parecer os descreve.

Restrições cumpridas:
- sem commit, push, merge ou deploy;
- sem rede e sem acesso a outros projetos;
- `web/` intocado.

> Execução **local** (testutils do soroban-sdk 28.0.0, contratos nativos). Não há evidência de Testnet.

## 1. Resumo

| Achado | Severidade | Situação | Evidência principal |
|---|---|---|---|
| F2-01: T05 no caminho do SP-4c | MEDIUM | **Corrigido** | `t05_sp4c_combined_residual_path`, 5 ROW, 1 EVID, 2 RAW |
| F2-02: validação incompleta dos papéis | MEDIUM | **Corrigido**: `issuer != Gate` exigido, mais 6 coincidências testadas e um controle | `construct` e N-04 (9 ROW) |
| F2-03: arquivo de evidência parcialmente filtrado podia passar | LOW | **Corrigido**: extração, famílias, IDs, diff e manifesto das fontes verificados | script e `f2-03-check.txt` (2 falhas injetadas, saída 1) |
| F2-04: precisão das evidências | LOW | **Corrigido** (4 itens) | snapshot integral do ledger, decodificador estruturado, RAW, MissingValue por asserção, spender direto |
| F2-05: numeração das condições | LOW | **Corrigido**: este relatório adota a numeração original (§6) | §6 e §7 |

Reexecução por `scripts/reproduce-task-002.sh`:
- **51/51** testes, sendo 16 originais e, entre eles, 6 assinados;
- phase2 com **35/35** (34 da Fase 2 mais o novo T05);
- spike histórico 16/16;
- script com saída 0.

O `results.txt` tem 220 linhas: 140 ROW, 13 REGR, 15 COST, 3 DELTA, 14 EVID, 3 DIFF, 25 CALL, 1 AUTH, 1 EXPECT e 5 RAW. Ficou idêntico em execuções repetidas.

## 2. Correções

### F2-01 (MEDIUM): T05 no mesmo caminho residual do SP-4c

Arquivo: `reference/task-002-native/src/phase2/sp.rs:212`, teste `t05_sp4c_combined_residual_path`.

O cenário é o mesmo do SP-4c. Há um resíduo de Ember (id 2, 50) em `(holder, payee)`, deixado pelo Executor de laboratório, que depois o lê e o reatesta no mesmo ledger (`x_move_peek`). Não houve mudança na superfície definitiva.

| Variante, no mesmo resíduo | Resultado | Conferências |
|---|---|---|
| sem credencial do agente | `Auth(ember)` | `with` exige snapshot tipado e ledger integral idênticos; o resíduo é conferido diretamente |
| agente incorreto (Nova assina o id 2) | `Auth(ember)` | idem |
| titular assina no lugar do agente | `Auth(ember)` | idem |
| entrada válida de Ember (sucesso residual) | `Ok` | titular 1000 → 950, destinatário 0 → 50, allowance 400 → 350, `State(2) = {spent 50, seq 1, revoked false, last_corr = corr residual}`, `Ctx` removido, `State(1)`, Grants, `holder2` e `other` intocados |
| controle L+1, a mesma reatestação com entrada válida | `Gate::StaleContext` | resíduo preservado |

Os eventos brutos das duas primeiras negativas estão preservados (RAW).

Isso fecha a família X-03 da matriz X-01 a X-10 (C09 na numeração original, §6). Continua valendo que o sucesso residual com credencial válida é o limite reconhecido do SP-4c (RR-1). A garantia de origem depende do código do Executor.

### F2-02 (MEDIUM): emissor diferente do próprio Gate

Arquivo: `reference/task-002-native/src/gate.rs:162`.

`construct` agora exige as seis desigualdades entre emissor, token, Executor e Gate. A que faltava era `issuer != Gate`. A política escolhida foi **rejeitar** essa coincidência, não justificá-la. Com o emissor igual ao Gate, `issue` dependeria de uma autorização que o Gate só concede como invoker. Em Config imutável, isso não dá nenhum caminho legítimo de uso.

Teste: N-04 em `conditions.rs:312`.
- As seis coincidências, com o endereço do Gate previsto para aparecer na própria Config, dão `Error(Contract, #18)`.
- No controle, os papéis são distintos e o Gate fica no endereço previsto. A emissão é demonstrada com assinaturas Ed25519 reais, e `Env::auths` observa o titular e o emissor.

Na TASK-004, a regra também foi verificada nos Wasm. O INIT-02 cobre `issuer == Gate` e `issuer == token`. O INIT-01 confere papéis e endereços antes de qualquer uso (manifesto).

### F2-03 (LOW): completude das evidências

Arquivo: `scripts/reproduce-task-002.sh`.
- A extração confere o status do `sed` e do `grep` separadamente. Nenhuma linha é erro.
- `results.txt` é conferido com **contagem exata por família** e **42 identificadores obrigatórios**.
- O diff informativo do A0 distingue diferença esperada (status 1) de erro operacional (status maior que 1). `git show` com falha encerra o script.
- O diff do A0 precisa continuar idêntico ao da Fase 2.
- As fontes efetivas são registradas por SHA-256 antes da execução (`sources.sha256`) e conferidas depois. `run-manifest.txt` associa o `results.txt` a esse manifesto. Isso resolve o ponto do parecer de que o SHA-base não identifica arquivos novos.
- Dois passos novos: um diretório de build dedicado e `cargo clean -p` do pacote antes do build (ver §5.2).

Controle negativo (`evidence/task-002-remediation/f2-03-check.txt`): uma cópia descartável fora do repositório, com o mesmo método do parecer (`GIT_DIR` explícito, `GIT_OPTIONAL_LOCKS=0`).
1. **Linha ROW suprimida**, com o teste ainda passando e o manifesto da cópia regenerado. O cargo passou (51 e 35 testes), mas a família ficou com 139 em vez de 140. O script saiu com 1.
2. **Objeto Git indisponível** só no passo `git show`. O script saiu com 1.

O script do repositório termina com 0.

### F2-04 (LOW): precisão das evidências de teste

| Ponto do parecer | Correção | Onde |
|---|---|---|
| O snapshot cobria os ids 1–6 e três pares; o N-03 usava o id 7 | O snapshot tipado agora cobre os ids 1–7 e 99. **Além disso, toda rejeição compara a cópia integral das entradas do ledger** (`Env::to_ledger_snapshot`): instâncias, persistent, temporary, nonces e código, com `live_until`. A única tolerância é a restauração automática do testutils (§5.1). | `mod.rs:234`, `mod.rs:281`, `with` em `mod.rs:507` |
| Decodificador textual único | São três conferências. (1) Decodificador textual (o original). (2) **Decodificador estruturado**, que lê os campos XDR do evento: tópico `ScVal::Error`, `contract_id` do emissor e o primeiro `ScVal::Address` dos dados. (3) Conferência contra o `Error` estruturado devolvido pela raiz. (1) e (2) precisam coincidir em toda rejeição. Os eventos brutos dos casos críticos estão preservados (5 RAW: SP-7 e T05/SP-4c). | `mod.rs:658`, `mod.rs:702`, `mod.rs:722` |
| "Mesma assinatura" no SP-2; MissingValue sem asserção | O rótulo DIFF do SP-2 agora diz "fixture equivalente por caso (novo Lab e novas chaves Ed25519 a cada cenário)". O T18 exige por asserção `Error(Context, MissingValue)` para cada nome ausente. | `sp.rs`, `surface.rs:76` |
| Spender compartilhado inferido de `last_corr` | O teste confere diretamente `Gate.config().executor == exec` e a allowance única `(owner, exec)`, de 400 para 300 com os dois agentes. A desigualdade de `last_corr` fica como observação auxiliar. | `tests.rs:159` |

Observação da conferência (3): uma falha de auth numa sub-chamada chega à raiz como `Error(Context, InvalidAction)`. O tipo Auth e o endereço vêm, portanto, do evento estruturado (2), não do erro da raiz.

### F2-05 (LOW): numeração

A §6 usa a **numeração original** do parecer definitivo da Fase 1C, como mapeada no parecer da Fase 2 (§6.4). Também se mantém a distinção entre R-1 a R-5 (regressões, `regress.rs`) e RR-1 a RR-9 (riscos residuais). O relatório da Fase 2 (`docs/TASK-002-PHASE2-REPORT.md`) **não foi alterado**: é evidência histórica, com hash conferido pelo script. Onde a numeração dele divergir, vale a deste relatório.

## 3. Referência reproduzível anterior à extração para Wasm

A implementação nativa revisada e remediada foi congelada em **`reference/task-002-native/`**. É um crate autônomo, com o `Cargo.lock` próprio idêntico ao da Fase 2 (`9a069aeb…2815`). O workspace raiz da TASK-004 o exclui.

- `reference/task-002-native/MANIFEST.sha256` lista os 19 arquivos com SHA-256. O script confere o manifesto a cada execução.
- A versão **revisada pelo revisor independente**, antes desta remediação, pode ser reconstruída integralmente: os 41 arquivos do manifesto do parecer.
  - **33** correspondem sem inversão.
  - **6** são reconstruídos revertendo `evidence/task-002-remediation/remediation.diff` (425 linhas) com `patch -R -p1`.
  - **2** são as versões históricas de `README.md` e `scripts/reproduce-task-002.sh`, preservadas em `evidence/historical/task-002-phase2/`.
- Verificação: os 41 arquivos coincidem com `evidence/task-002-remediation/reviewed-tree.sha256`. `scripts/reproduce-task-002.sh` refaz essa conferência a cada execução (`reviewed-tree.check`).

> **Errata (W-04, revisão da TASK-004, 24/12/2026).** A versão anterior deste item dizia que "os 35 arquivos não tocados" estavam idênticos. Isso estava errado: eram 33 correspondências diretas. O `README.md` e o `scripts/reproduce-task-002.sh` da raiz já diferiam dos históricos, e o patch cobre só os 6 fontes. As duas versões históricas foram recuperadas byte a byte (hashes `130be400…` e `de55c33f…`) e estão preservadas. A prova dos 18 arquivos Rust/Cargo não muda.
- Mapeamento de caminhos: o `src/` e o `Cargo.toml` da raiz revisada estão hoje em `reference/task-002-native/`.

| Arquivo da referência | SHA-256 |
|---|---|
| `Cargo.toml` | `e689fab9028f5200150a5192474f8358e81d3d1e2cd76e4d356cdc854e472af6` (= parecer) |
| `Cargo.lock` | `9a069aeb0c9a2b2e8678f270098442022c18b924081509cd79ea51dbe0292815` (= parecer) |
| `src/gate.rs` | ver `MANIFEST.sha256` (remediado em F2-02) |
| `src/executor.rs` | `0b8053187ea96b0dc57e5e8c93666ef85efa6a8f57c04255ac00ff29a1a2ac9a` (= parecer) |

Comando: `./scripts/reproduce-task-002.sh`, da raiz.

Evidências novas: `evidence/task-002-remediation/`. As da Fase 2 (`evidence/task-002-phase2/`) foram preservadas e conferidas por hash (22 arquivos preservados).

## 4. Reexecução

| Etapa | Resultado |
|---|---|
| `cargo build --locked --lib` (no_std) | Ok |
| Suíte completa | 51/51 |
| Filtro original16 | 16/16 |
| Filtro signed6 | 6/6 |
| Filtro phase2 | 35/35 |
| Spike histórico | 16/16, diff vazio (exceto a linha de tempo) |
| Diff A0 × 97a9c6a | idêntico ao da Fase 2 |
| Evidências preservadas | 22 arquivos intactos |
| Famílias e identificadores | exatos (140 ROW … 5 RAW; 42 IDs) |

Diferenças do `results.txt` em relação à Fase 2:
- só acréscimos: 5 ROW do T05, 6 ROW do N-04, 1 EVID do T05, 1 EVID de LEDGER, 5 RAW;
- o rótulo DIFF do SP-2;
- os valores absolutos de COST (§5.3).

Nenhum resultado anterior mudou de valor.

## 5. Observações e incidentes

### 5.1 Restauração automática do testutils numa rejeição (T14)

A comparação integral do ledger encontrou, no T14, uma diferença depois de uma rejeição:
- duas instâncias que já estavam arquivadas (`live_until` 14 605 < L = 19 920) voltaram com `live_until` 24 015;
- o conteúdo ficou idêntico.

O testutils restaura automaticamente entradas arquivadas quando são acessadas, mesmo que a invocação falhe. Na rede, isso exigiria `RestoreFootprintOp` explícito. A comparação aceita só essa mudança (expirada antes da chamada, viva depois, mesmo conteúdo) e a registra (`EVID | LEDGER`). Qualquer outra diferença falha.

### 5.2 Binário reutilizado de outra árvore (incidente corrigido)

Para investigar §5.3, compilei uma cópia experimental no mesmo diretório `target/` da referência. Eram os mesmos caminhos relativos. O Cargo decide se um binário está atualizado pelo mtime, então a execução seguinte da referência reaproveitou o binário experimental. O sintoma foi um `results.txt` com os custos antigos.

Detectei ao comparar, byte a byte, a suíte portada para os contratos extraídos (TASK-004) com a referência. Correção:
- o script passou a fixar `CARGO_TARGET_DIR` no diretório do crate;
- e a rodar `cargo clean -p` do pacote antes do build, para a referência e para o spike.

As evidências finais foram regeneradas com build limpo. O `results.txt` final é o produzido pelas fontes do `MANIFEST.sha256`.

### 5.3 Custos absolutos deslocados; deltas idênticos

Com o snapshot tipado lendo também as chaves ausentes 7 e 99 antes da execução medida, os valores absolutos de COST mudaram. Com 2 mandatos, por exemplo, A3+A9/base foi de 1 076 718 para 1 079 756 e A9-H de 1 102 265 para 1 105 303.

Os deltas da atestação ficaram **idênticos**: +21 404 de emissão, +4 143 de verificação e +25 547 no total (+2,37 %). A única diferença foi de 18 para 17 stroops na estimativa de taxa com 52 mandatos.

A causa foi confirmada por controle. Na mesma cópia, com `IDS = 1..=6`, os 15 COST voltam aos valores exatos da Fase 2. Sem a cópia integral do ledger, mas com `IDS` ampliado, os valores novos se mantêm. A leitura de chaves ausentes antes da medição altera o estado do host de teste e o custo de busca. Isso reforça o RR-8: custos absolutos nativos são sensíveis à fixture, e a comparação vale entre variantes na mesma fixture.

## 6. Critérios C01–C12 (numeração original, conforme o parecer §6.4)

| ID original | Situação após a remediação | Evidência |
|---|---|---|
| C01 Escopo do ledger | Sim | SP-4e, SP-9, T05/SP-4c controle L+1 |
| C02 Consumo no mesmo ledger | Sim, limite reconhecido | SP-4c, R-5 e T05/SP-4c: sucesso residual com corr anterior |
| C03 Três isolamentos | Sim | T08, T09, T16, R-1 |
| C04 Limites do Executor | Sim, sob premissas | RR-1/RR-5. O efeito depende do código do Executor. |
| C05 Ausência segura | Sim | T11, T12 |
| C06 TTL, restauração e revogação | Local | T12–T14, §5.1 |
| C07 Rollback com resíduo | Sim | T16, SP-8, T05/SP-4c. Agora com igualdade **integral** do ledger. |
| C08 Assinatura anterior e contexto anterior | Sim | SP-9, T05/SP-4c |
| C09 Matriz X-01 a X-10 | **Sim** (era Parcial) | X-03 fechado pelo F2-01. Demais conforme o parecer §6.4. |
| C10 Positividade e aritmética | Sim | C-POS |
| C11 Limites de complexidade | Sim, relativo | T19. Sensibilidade à fixture documentada (§5.3). |
| C12 Pares incompatíveis | Sim | C-PAIR, C-AMT, T09 |

Com isso, o T05 passa a **Sim**: as negativas e o sucesso estão combinados no mesmo caminho do SP-4c. O G8 passa a **Sim**: as lacunas de teste do parecer estão fechadas.

## 7. Riscos e regressões

- **R-1 a R-5** (regressões, `regress.rs`): inalterados, 13 linhas REGR.
- **RR-1 a RR-9** (riscos residuais): inalterados em substância.
  - RR-1 e RR-2 foram exercitados nos Wasm da TASK-004: hash do código em cada endereço, e WrongWiring e InvalidConfig com o par Wasm.
  - RR-9 ganhou cobertura local na TASK-004 (AT-14: Standard, Forced e Recovery rejeitados).

## 8. Arquivos

- Alterados, agora em `reference/task-002-native/src/`: `gate.rs`, `tests.rs`, `phase2/{mod,sp,conditions,surface}.rs`.
- Novos:
  - `reference/task-002-native/{README.md,MANIFEST.sha256}`;
  - `evidence/task-002-remediation/` (logs, `results.txt`, `summary.txt`, `versions.txt`, `sources.sha256`, `run-manifest.txt`, `preserved.*`, `manifest.check`, `remediation.diff`, `reviewed-tree.sha256`, `f2-03-check.txt`, `spike-*`, `a0-vs-97a9c6a.diff`).
- Reescrito: `scripts/reproduce-task-002.sh`.
- Preservados (hash conferido):
  - `docs/TASK-002-{DESIGN,DESIGN-ADDENDUM,SPIKE-REPORT,PHASE2-REPORT}.md`;
  - `spikes/task-002-a9h/*`;
  - `evidence/task-002-phase2/*`;
  - `results.txt` da raiz.

Os arquivos `*.log` das evidências são ignorados pelo `.gitignore` do repositório (`*.log`). As evidências versionáveis são os `.txt` e os `.diff`.
