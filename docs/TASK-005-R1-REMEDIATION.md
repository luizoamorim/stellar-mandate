# TASK-005 R1: Remediação da revisão independente (R1-01 a R1-04)

Estado: **remediação concluída** (25/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`.

Entrada: `<parecer:TASK-004-R1-TASK-005>`, SHA-256 `bd8530c101786c8deb02be4738a2669800025c594ee731145a0769409a1f0621`.

> **Errata R2 (F-02).** A versão anterior desta linha citava `402e9576…9b5c`, que é o SHA do parecer da rodada TASK-002/004, não o deste. Corrigido conforme o parecer final da R1 (`<parecer:TASK-005-R1-final>`, SHA-256 `78cbdbeb4b8c4468747fa94cb0f9709eb4f36cd68291740571203887fceda897`).

Vereditos do parecer de entrada:
- TASK-004 R1: PASS_WITH_CONDITIONS;
- TASK-005: PASS_WITH_CONDITIONS;
- pacote v2: **PASS**;
- Testnet: BLOCKED.

Tudo local e offline:
- sem RPC, Testnet, identidades reais, financiamento, deploy, commit, push ou merge;
- frontend e infraestrutura intocados;
- sem acesso a outros projetos.

Chaves Ed25519 efêmeras foram geradas **só dentro dos testes locais**, como autorizado: em memória, sem persistência e sem uso em rede. Verifiquei o espaço em disco antes de cada build (9 a 10 GiB livres).

## 0. Preservação da v2 aprovada

- **Contratos de produção não alterados.** `contracts/` e `crates/` estão idênticos aos da TASK-005 revisada. As fontes de contrato do `manifest.json` da v2 conferem.
- **Wasm, ABI e pacote não alterados.**
  - `dist/mandate-interfaces/v2/` não foi tocado.
  - O script regenera o pacote numa área temporária e exige igualdade byte a byte (17 arquivos).
  - O `SHA256SUMS` da v2 tem digest `3cd365e5…e81c`, o aprovado, conferido pelo script.
  - O da v1 tem `57e11ff2…7966`.
- **Evidência revisada da TASK-005 preservada.** Os 76 arquivos de `evidence/task-005/` e de `dist/mandate-interfaces/v2/` estão fixados em `integration-tests/expected/preserved-task-005.sha256` e são conferidos a cada execução. As novas evidências vão para `evidence/task-005-r1/`.
- **Nenhuma correção exigiu mudança de contrato.** As quatro correções estão em testes, harness, scripts e documentação.

## 1. Resumo

| Achado | Severidade | Situação | Evidência |
|---|---|---|---|
| R1-01: S5 com duas entradas sintéticas | MEDIUM | **Corrigido** | S5 só do fluxo confirmado real, desde a implantação, com ordem monotônica única. 3 issued, 4 executed e 1 revoked exigidos. Nenhum evento nas duas negativas. Conciliação completa nos dois modos. Resumo derivado dos valores lidos. |
| R1-02: indexador supunha transações completas | MEDIUM para integração | **Corrigido**, com os limites documentados | Chave por evento (rede, contrato exato, hash da transação, índice original). Testes de páginas de todos os tamanhos, transação dividida, sobreposição, retomada por checkpoint, reingestão, duplicata inconsistente, vários eventos na mesma transação, outro Gate e outra rede. |
| R1-03: validação parcial de esquema e histórico | LOW | **Corrigido** | `v = 1` exigido, emissor exato e esquema exato. 11 variantes incompatíveis de eventos reais rejeitadas; 12 históricos inconsistentes rejeitados. Conciliação contra Grant, State, ordem e revogação terminal. |
| R1-04: precisão dos relatórios | LOW | **Corrigido** | Errata e correções em `docs/TASK-005-IMPLEMENTATION.md` e em `docs/TASK-005-CONTRACT-INTERFACES.md`; READMEs dos pacotes identificados à parte. |
| Condição de reprodução do parecer (§1) | — | **Cumprida** | Script completo da TASK-004 executado na árvore reconstruída, script completo da TASK-005 na árvore atual e script da TASK-002 (§6). |

## 2. R1-01: S5 com eventos reais

`integration-tests/tests/single_holder.rs`, nos dois modos.

- **Fonte dos eventos.** `Demo::feed` grava, para **toda** invocação raiz feita por `with` desde a implantação (bootstrap incluído), os eventos de contrato confirmados (`Env::events().all()`). Cada evento leva:
  - a rede;
  - o cursor (ledger, **ordem monotônica única** da invocação, índice original);
  - o hash de transação de laboratório;
  - o contrato exato.

  Nada é sintetizado. O teste exige que o cursor seja estritamente crescente em todo o fluxo.
- **Bootstrap.** O fluxo contém exatamente as duas emissões reais (`Issued{id 1, expires = Grant(1).expires}`, `Issued{id 2, …}`).
- **Cada passo** exige os eventos confirmados daquela chamada. A ordem das oito transições do Gate no fluxo é esta (errata R2, F-02: a versão anterior invertia a emissão do id 3 e a 4ª execução):

  | Ordem | Transição | Efeito |
  |---:|---|---|
  | 1 | issued · id 1 (bootstrap) | Nova, expires 1000, cap 200 |
  | 2 | issued · id 2 (bootstrap) | Ember, expires 1000, cap 200 |
  | 3 | executed · id 1 | 120, `seq_after` 1 |
  | 4 | executed · id 2 | 150, `seq_after` 1 |
  | 5 | executed · id 1 | 80, `seq_after` 2 (restam 50 de allowance) |
  | 6 | executed · id 2 | 50, `seq_after` 2 (total transferido 400) |
  | 7 | issued · id 3 | Nova, expires 1000 |
  | 8 | revoked · id 2 | `seq` 2, transição terminal |
- **Negativas.** A do cap (`CapExceeded`) e a da allowance (`#101`) exigem zero eventos e fluxo do mesmo tamanho. O mesmo vale para os dois passos novos de S5-06.
- **Revogação distinta de falta de capacidade (S5-06).** Depois de repor 30 de allowance, o id 2 dá `Revoked` e o id 1 dá `CapExceeded`. Isso responde à observação do parecer (§3) de que o S5, isolado, não distinguia os dois casos.
- **Conciliação.** O indexador percorre o fluxo inteiro, paginado de 2 em 2, e exige:
  - **3 issued, 4 executed, 1 revoked** e 0 rejeitados;
  - por id, contra Grant (`expires`) e State: seq, spent, revogação terminal com `seq` correto;
  - executado 400 = crédito do destinatário = débito do titular;
  - supply 1000 constante;
  - allowance 30, intocada pelas negativas.
- **Resumo.** A linha `JOURNEY` só imprime valores lidos:

  `titular=600 destinatário=400 allowance=30 supply=1000 spent=200/200/0 seq=2/2/0 revogado=[2] expires=1000/1000/1000 eventos: issued=3 executed=4 revoked=1 (soma executada 400)`, igual nos dois modos.

## 3. R1-02: semântica do indexador de laboratório

`integration-tests/src/harness.rs`, seção "events (TASK-005, R1)".

- **`RawEvent`**: rede, `Cursor{ledger, tx_order, index}`, `tx_hash`, contrato exato (`ScAddress`), tipo, tópicos e dados.
  - O `index` é o **índice original e estável** do evento entre **todos** os eventos de contrato confirmados da transação, inclusive os do token.
  - O `tx_hash` é um valor de **laboratório**: SHA-256 de rede, ledger e ordem. É único e estável dentro da execução, mas **não** é um hash de transação de rede.
- **`Indexer::new(rede, gate)`**: vinculado a uma rede e a um endereço exato de Gate.
  - **`ingest(batch)`**:
    - evento de outra rede ou contrato, ou de tipo diferente de `Contract` → ignorado;
    - falha de esquema → rejeitado e registrado;
    - chave `EventKey{rede, contrato, tx_hash, índice}` repetida com o mesmo conteúdo → duplicata, ignorada;
    - mesma chave com conteúdo diferente → **erro**.
  - **`checkpoint`**: maior cursor processado.
  - **`sync(fonte, página)`**: busca páginas a partir do checkpoint.
- **`source_page`**: simula uma consulta paginada por cursor sobre o fluxo bruto de todos os contratos. Uma página pode dividir uma transação.

| Teste | Verificação |
|---|---|
| EV-06 | Fluxo real (15 eventos de todos os contratos, 7 do Gate), páginas de 4, conciliação com Grant e State dos ids 1 e 2. |
| EV-07 | Uma transação com dois `mandate_executed` e dois `transfer` (índices 0 a 3; os do Gate são 0 e 2). Páginas de **todos** os tamanhos, de 1 ao total, dão as mesmas linhas da ingestão integral. |
| EV-10 | Fonte com 26 eventos de 2 Gates e 2 redes (outra passphrase, outra implantação):<br>- só o Gate e a rede configurados são indexados;<br>- páginas sobrepostas não geram duplicatas;<br>- parar depois de 3 páginas, persistir o estado e retomar pelo checkpoint dá o mesmo resultado da passagem única;<br>- a reingestão completa só gera duplicatas;<br>- um evento forjado com a mesma chave e outro conteúdo → erro. |

**Limites (documentados).** É um indexador de **laboratório**:
- sem persistência;
- sem RPC;
- sem tratamento de reorganização, retenção ou falhas de rede;
- com hash de transação de laboratório.

A persistência operacional e o consumo de eventos de rede pertencem à **TASK-007**. Não copie este indexador como consumidor real (`docs/TASK-005-CONTRACT-INTERFACES.md` §2.2).

## 4. R1-03: esquema e histórico

- **Decodificação estrita.** `decode_gate_event` exige:
  - tópicos exatamente `[Symbol(nome conhecido), U32(id)]`;
  - dados em map com **exatamente** as chaves do evento e com os tipos exatos;
  - **`v == SUPPORTED_EVENT_V` (1)**, constante do consumidor e distinta da constante do produtor.

  Qualquer outra forma é rejeitada com o motivo.
- **Filtro de emissor.** `Demo::gate_events` filtra pelo **endereço exato** do Gate, não mais por prefixo de nome. O EV-03 confere tipo e emissor no próprio evento do Gate. O EV-05 exige que a raiz retorne literalmente `false`.
- **SCH-01** (dois modos). Os 4 eventos reais do Gate (2 issued do bootstrap, 1 executed, 1 revoked) decodificam. Variantes de eventos **reais**, cada uma com um campo alterado, são rejeitadas pelo decodificador e pelo indexador (`rejected`, sem linha indexada):
  - `v = 2`;
  - `v` do tipo U64;
  - `amount` ausente;
  - campo extra `corr`;
  - `amount` do tipo U32;
  - `seq_after` do tipo I128;
  - três tópicos;
  - id do tipo U64;
  - nome desconhecido;
  - dados que não são map;
  - `revoked` com as chaves de `issued`.
- **SCH-02.** O mesmo evento vindo de outro contrato ou de outra rede é ignorado.
- **SCH-03.** `reconcile_history` rejeita 12 históricos inconsistentes e aceita o controle consistente:
  - sem issued;
  - `expires` diferente do Grant;
  - dois issued;
  - lacuna de sequência;
  - sequência repetida;
  - sequência incompleta;
  - soma diferente de spent;
  - execução após revogação;
  - revogação com seq errada;
  - revogação ausente com `State.revoked`;
  - revogação sem `State.revoked`;
  - duas revogações.

## 5. R1-04: documentação

- **`docs/TASK-005-IMPLEMENTATION.md`** (errata R1 no topo):
  - "148 ROW comuns, 149 brutas no Wasm";
  - "quatro endereços distintos por seis desigualdades";
  - S5 reescrito (§4) com a origem real dos eventos;
  - EV-06, EV-07, EV-10 e SCH documentados;
  - restauração em rede marcada como **não validada**;
  - limites do indexador de laboratório (§8).
- **`docs/TASK-005-CONTRACT-INTERFACES.md`**:
  - estado "v2 aprovada para integração local", com o digest;
  - regras de consumo precisadas: vinculação, validação, deduplicação por evento, conciliação, paginação e retomada, limite do laboratório;
  - S5 com a origem real.
- **READMEs dos pacotes.** Ficam fora do `SHA256SUMS` por desenho e agora são identificados à parte em `evidence/task-005-r1/package-readmes.sha256`:
  - `dist/mandate-interfaces/README.md` `00a1f3d7…`;
  - `v1/README.md` `00f8b71a…`;
  - `v2/README.md` `8274dedc…`, igual ao parecer.
- **Executáveis nativos dependentes do caminho.** O parecer observou que `env!("CARGO_MANIFEST_DIR")` em `harness.rs` incorporava o caminho absoluto de compilação. `repo_root()` passou a ler `CARGO_MANIFEST_DIR` em tempo de execução. Não verifiquei em duas cópias se os hashes dos executáveis ficaram independentes do caminho, porque há outras fontes possíveis de diferença. O manifesto continua registrando o hash dos executáveis por execução.

## 6. Validação

| Execução | Resultado |
|---|---|
| `scripts/build-and-test-task-005.sh` (árvore atual), `evidence/task-005-r1/` | **Saída 0.** Os resultados estão listados abaixo da tabela. |
| `scripts/run-task-004-on-reconstructed.sh`, que roda o `scripts/build-and-test-task-004.sh` **completo** na árvore TASK-004 reconstruída (`evidence/task-005-r1/task004-reconstructed/`) | **Saída 0.** Árvore reconstruída: 45 de 45 fontes. No script interno: pacote v1 regenerado idêntico; port 51/51 (phase2 35/35); 27/27 nativos e 27/27 Wasm; ABI 2/2; clientes 1/1; recursos 1/1; paridade em 148 ROW. Nove arquivos idênticos byte a byte aos oficiais da TASK-004 R1: `artifacts`, `results-native`, `results-wasm`, `abi`, `generated-clients`, `costs`, `task002-ported-results`, o diff do port e `sources.sha256`. |
| `scripts/reproduce-task-002.sh` (`evidence/task-002-r1/`) | **Saída 0.** Referência 51/51, filtros 16, 6 e 35. `results.txt` idêntico ao revisado (`1d34825a…`). Spike 16/16, normalizado igual ao histórico. Árvore revisada da Fase 2: 41 de 41. 32 evidências preservadas. |

Resultados do script da TASK-005:
- Preservação:
  - evidência revisada e v2 intactas (76 arquivos);
  - digests v1 e v2 aprovados.
- Reconstrução da TASK-004:
  - 45 de 45 fontes reconstruídas;
  - v1 recompilado = pacote v1.
- Builds:
  - build A = build B;
  - só o Gate difere da v1;
  - pacote v2 regenerado idêntico;
  - ABI v1 → v2 = 3 eventos.
- Suítes:
  - port 51/51 (phase2 35) com o diff v2 fixado;
  - matriz TASK-004 com 27/27 por modo e 148 ROW comuns idênticas às da R1 (saída nativa completa igual byte a byte, `71023f40…`);
  - TASK-005 com 16/16 nativos e 16/16 Wasm, mais 1 teste de histórico;
  - ABI 3/3, clientes gerados 2/2, recursos 1/1 e 1/1.
- Paridade: 90 linhas ROW/EVENT.
- Artefatos: `artifacts.txt` `ab5a6040…`, igual ao da TASK-005 revisada.

## 7. Arquivos

- Alterados:
  - `integration-tests/src/harness.rs`: decodificador estrito, fluxo confirmado com metadados, indexador, `Opts.network`, `repo_root` em tempo de execução;
  - `integration-tests/tests/events.rs` (EV-03, EV-05, EV-06, EV-07, EV-10);
  - `integration-tests/tests/single_holder.rs`;
  - `scripts/build-and-test-task-005.sh` e `scripts/lib/make-task004-to-task005-diff.sh`;
  - `docs/TASK-005-IMPLEMENTATION.md` e `docs/TASK-005-CONTRACT-INTERFACES.md`.
- Novos:
  - `integration-tests/tests/event_schema.rs`;
  - `integration-tests/expected/preserved-task-005.sha256`;
  - `scripts/run-task-004-on-reconstructed.sh`;
  - `evidence/task-005-r1/` (com `task004-to-task005.diff`, 19 arquivos);
  - este relatório.
- Preservados:
  - `contracts/`, `crates/`;
  - `dist/mandate-interfaces/v1/` e `v2/`;
  - `evidence/task-005/`, `evidence/task-004-r1/`, `evidence/task-002-*` e `evidence/historical/`;
  - `reference/` e `spikes/`.

## 8. Limites que permanecem

- Só host local. Ficaram sem validação na rede:
  - eventos, ordem, índices e hashes reais de transação;
  - indexador de rede;
  - custos pagos;
  - restauração.
- As políticas registradas no parecer são intencionais e continuam documentadas:
  - titular inelegível pode emitir mandato;
  - o agente não precisa ser elegível;
  - uma suspensão de elegibilidade não invalida entradas anteriores; a revogação é que é terminal.
- O limite SP-4c da A9-H continua valendo: a origem do contexto depende do código do Executor instalado.
