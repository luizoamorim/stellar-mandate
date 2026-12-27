# TASK-005: Eventos do Gate e independência entre elegibilidade e autorização delegada

Estado: **TASK-005_READY_FOR_REVIEW** (24/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`. Autorização: revisão independente da TASK-002/004 (revisor independente), que liberou o início da TASK-005.

Tudo local e offline:
- sem RPC, deploy, financiamento, commit ou push;
- `web/` e a infraestrutura da TASK-007 intocados;
- sem acesso a outros projetos.

> **Escopo da evidência.** Os testes "wasm" carregam os artefatos reais da v2 no host de teste do soroban-sdk 28.0.0 (env-host 28.0.2). Os testes "native" usam os mesmos contratos compilados em Rust nativo. Nada foi validado na Testnet.

> **Errata e remediação R1 (revisão independente da TASK-004 R1 e TASK-005, revisor independente, 25/12/2026).** O registro completo está em `docs/TASK-005-R1-REMEDIATION.md`. Correções nesta página:
> - **R1-01:** na versão revisada, o S5 continha duas entradas sintéticas (as emissões do bootstrap, construídas com constantes e uma transação fictícia 0), e a ordem global do índice estava invertida. Agora o S5 usa só o fluxo confirmado real, desde a implantação, com ordem monotônica única (§4).
> - **R1-02:** o indexador de laboratório deduplicava por transação. Agora deduplica por evento: rede, contrato exato, hash de transação de laboratório e índice original (§2.1 e §8).
> - **R1-03:** o consumidor exige `v = 1`, o emissor exato e o esquema exato, e a conciliação confronta Grant, State, ordem e revogação terminal.
> - **R1-04:**
>   - "148 ROW por modo" significa 148 ROW **comuns** aos dois modos; o arquivo Wasm tem 149 brutas por causa da linha exclusiva de hash instalado (INIT-01);
>   - a Config exige **quatro endereços distintos** (emissor, token, Executor, Gate), verificados por **seis desigualdades**;
>   - a restauração em rede não foi validada (§8);
>   - os READMEs dos pacotes ficam fora do `SHA256SUMS` e são identificados à parte (`evidence/task-005-r1/package-readmes.sha256`).

## 1. Resumo

| Item | Resultado |
|---|---|
| Eventos | `mandate_issued`, `mandate_revoked` e `mandate_executed`, emitidos **só pelo Gate**, uma vez por transição confirmada. Esquema versionado (`v = 1`) e dados mínimos, sem endereços. |
| Mudança de código | Só o Gate (`mandate_gate.wasm`: 13 712 → 15 174 bytes) e os três tipos de evento em `mandate-interfaces`. Executor, token e identidade ficaram **byte a byte idênticos** à v1. |
| ABI v1 → v2 | Exatamente 3 entradas novas (os eventos). Funções, tipos e erros iguais. |
| Testes novos | *(R1: 16 cenários × 2 mais 1 teste de histórico; `events` 8, `independence` 6, `single_holder` 1, `event_schema` 1 + 1. Paridade em 90 linhas.)* Na versão revisada: 13 cenários × 2: `events` 6, `independence` 6, `single_holder` 1. São 13 `::native` e 13 `::wasm`, todos aprovados. Paridade: 82 linhas ROW/EVENT nativas iguais às Wasm. |
| Regressão | Matriz TASK-004: 27/27 nativos e 27/27 Wasm, com as 148 ROW comuns aos dois modos (149 brutas no Wasm, pela linha de hash instalado do INIT-01) idênticas às de `evidence/task-004-r1`. A saída nativa completa é igual byte a byte. Suíte TASK-002 portada: 51/51 (phase2 35/35), com diff fixado. |
| Cenário S5 | Titular único: total_supply 1000 MDA, allowance 400, cap 200 por mandato. Os caps e a allowance foram esgotados, e eventos, State, saldos, allowance e supply foram reconciliados. |
| Custo dos eventos | Wasm: +0,95 % a +2,16 % de instruções, +136 a +180 bytes de evento e **zero** escritas adicionais. O primeiro `issue` paga mais aluguel pelo código maior (§7). |
| Pacote para a infraestrutura (TASK-007) | `dist/mandate-interfaces/v2/`: wasm, spec JSON e Rust limpos, ABI canônica, `manifest.json` e `SHA256SUMS`, mais um README fora do `SHA256SUMS`, identificado à parte. A v1 (TASK-004) continua separada e congelada. |
| Reprodução | `scripts/build-and-test-task-005.sh`, saída 0. Atual (R1): `evidence/task-005-r1/`. Histórico (revisado): `evidence/task-005/`. |

## 2. Eventos

| Evento | Quando | Tópicos | Dados (`map`) |
|---|---|---|---|
| `mandate_issued` | No fim de `issue`, depois de criar Grant e State e de estender os TTLs | `["mandate_issued", id: u32]` | `v: u32`, `expires: u32` |
| `mandate_revoked` | Só na transição `revoked: false → true` | `["mandate_revoked", id: u32]` | `v: u32`, `seq: u32` |
| `mandate_executed` | No hook `transferred`, depois de gravar State. A autorização do agente já foi exigida. | `["mandate_executed", id: u32]` | `v: u32`, `seq_after: u32`, `amount: i128` |

- **Definição e emissão.** Os eventos estão em `crates/mandate-interfaces/src/lib.rs`: `MandateIssued`, `MandateRevoked`, `MandateExecuted` e `EVENT_SCHEMA_V = 1`, com `#[contractevent]`. São emitidos em `contracts/mandate-gate/src/lib.rs`, nas funções `issue`, `revoke` e `settle`.
- **Por que nas funções internas.** Como a emissão fica nelas, as baselines A3+A9 da TASK-002 também emitem. Por isso os deltas da atestação continuam iguais (+21 404, +4 143, +25 547), e a suíte portada só muda nos custos absolutos.
- **Dados mínimos.** O payload não traz endereços, credenciais, nonces, assinaturas nem dados de identidade. Não traz `cap` (fica em `grant(id)`), nem `corr`, porque a conciliação foi demonstrada sem ele, com `seq_after` e `amount`.
- **Metadados do indexador.** Rede, contrato, transação, ledger e índice do evento ficam com o indexador, não no payload.
- **Eventos mantidos.** Os do token (`mint`, `approve`, `transfer`, `compliance_set`, `identity_verifier_set`) e o `eligibility_changed` continuam iguais. O hook `created` não emite evento.

### 2.1 Validação dos eventos (`integration-tests/tests/events.rs`, nos dois modos)

| ID | Verificação | Resultado |
|---|---|---|
| EV-01 | `issue` sem emissor → `Auth(issuer)`, sem evento. `issue` válido → um `mandate_issued {v:1, expires:2000}`: 2 tópicos, chaves `[expires, v]`, sem endereço. Reemissão → `AlreadyIssued`, sem evento. | ✅ |
| EV-02 | Terceiro revoga → `Auth(holder)`, sem evento. Titular revoga → um `mandate_revoked {v:1, seq:1}`. Revogação repetida → Ok **sem** evento. Id ausente → `UnknownMandate`, sem evento. | ✅ |
| EV-03 | Agente errado, sem agente ou acima do cap → sem evento. Execute válido → um `mandate_executed {v:1, seq_after:1, amount:50}`. Ordem confirmada: `gate:mandate_executed` **antes** de `token:transfer`. Tipo `Contract`, emissor = Gate. | ✅ |
| EV-04 | SP-8a: a raiz falha depois do execute → `Caller(#777)`, **nenhum** evento confirmado (2 eventos de contrato ficaram em chamadas falhas e não foram emitidos). Retry com a mesma entrada → exatamente 1. | ✅ |
| EV-05 | SP-8b: a sub-chamada falha e a raiz confirma `Ok(false)` → nenhum evento do Gate, sequência não consumida. Retry → exatamente 1. | ✅ |
| EV-06 | *(R1: reescrito sobre o fluxo confirmado real, paginado de 4 em 4, com conciliação contra Grant e State.)* Duas ordens de agentes distintos (Nova id 1, Ember id 2), indexador local. Filtro por id; reconciliação por id: um issued, `seq_after` = 1..=seq sem lacunas, soma = spent, revoked ⇔ evento. Soma global 170 = saldo do destinatário = consumo da allowance = débito do titular. | ✅ |
| EV-07 | *(R1)* Uma transação com **dois** `mandate_executed` e dois `transfer` (índices originais 0 a 3). Páginas de **todos** os tamanhos, de 1 ao total, inclusive as que dividem a transação, dão as mesmas linhas. | ✅ |
| EV-10 | *(R1)* Fonte com 2 Gates e 2 redes: só o Gate e a rede configurados são indexados. Páginas sobrepostas não geram duplicatas. Retomada pelo checkpoint igual à passagem única. Reingestão completa só gera duplicatas. Mesma chave com conteúdo diferente → erro. | ✅ |
| SCH-01..03 | *(R1-03)* 11 variantes incompatíveis de eventos reais são rejeitadas: `v = 2`, tipos errados, campo ausente ou extra, tópicos, nome desconhecido, dados que não são map. O mesmo evento vindo de outro contrato ou de outra rede é ignorado. 12 históricos inconsistentes são rejeitados, e o controle consistente é aceito. | ✅ |
| EV-08 | Os três eventos do Gate: tópicos `[nome, id]`, campo `v` e nenhum endereço. | ✅ |
| EV-09 | `set_eligible` → só `identity:eligibility_changed`. `mint` → só `token:mint` (o `created` não emite). `approve` → só `token:approve`. | ✅ |

Para contar, usa-se `Env::events().all()`, que exclui os eventos de chamadas falhas. A contagem dos falhos é registrada à parte (`failed_events`).

## 3. Independência entre elegibilidade e autorização delegada (`tests/independence.rs`)

A **elegibilidade** é administrada pelo emissor (admin da Demo Identity) e verificada pelo token no `mint` e no `transfer_from`, para as partes da transferência.

A **autorização delegada** é formada por:
- o mandato no Gate (Grant e State, com titular e emissor no `issue`);
- a assinatura do agente sobre a tupla `move`;
- a atestação do Executor;
- a allowance do titular.

As duas são independentes: nenhuma substitui, consome ou reabre a outra.

| ID | Dimensão | Verificação e resultado |
|---|---|---|
| IND-01 | Autorização | Partes elegíveis sem assinatura do agente → `Auth(nova)`. O emissor/admin assina a tupla no lugar do agente → `Auth(nova)`. |
| IND-02 | Elegibilidade | Assinatura válida com destinatário inelegível → `Identity(#1)`; `seq` não consumida. `set_eligible` não altera Grant, State nem allowance e não emite evento do Gate. Depois de restaurar, a **mesma** entrada passa e emite 1 evento. |
| IND-03 | Elegibilidade e revogação | Titular inelegível: transferência barrada, mas ele ainda **revoga** (`mandate_revoked`) e ainda emite mandato com o emissor (`mandate_issued`). Depois de restaurar, a mesma entrada passa. |
| IND-04 | Elegibilidade do agente | O agente nunca foi habilitado e executa normalmente: não é parte do token. |
| IND-05 | Operações privilegiadas | O emissor não revoga mandato do titular (`Auth(holder)`). O emissor sozinho não emite mandato (`Auth(holder)`). O `mint` do emissor para conta inelegível → `Identity(#1)`: o privilégio está sujeito à identidade. |
| IND-06 | Revogação | Revogar não altera elegibilidade; remover elegibilidade não revoga. Mandato revogado com partes elegíveis → `Revoked`: a elegibilidade não reabre. O outro mandato continua. |
| IND-07 | Expiração | Mandato vencido com partes elegíveis → `Expired`. O vencimento não afeta a elegibilidade. |
| IND-08 | Limite acumulado | 120 de 200 → Ok. Destinatário inelegível no meio da série → `Identity(#1)`; `spent` e `seq` intactos. Depois de restaurar, +80 = cap exato. +1 → `CapExceeded`. |
| IND-09 | Sequência | A mesma entrada (seq 1) continua válida depois da interrupção por elegibilidade. Sequência antiga num mandato já no cap → `CapExceeded`, porque a ordem do hook verifica o cap **antes** da assinatura do agente. Sequência antiga com cap livre → `Auth(ember)`. |
| IND-10 | TTL | `live_until`: Grant(1) = State(1) = 18 280 (Gate), Eligible(payee) = 535 690 (identidade). São registros e TTLs independentes, e `set_eligible` não estende o mandato. **LOCAL:** depois do TTL do mandato, State é preservado pela restauração do testutils e a elegibilidade continua viva. |
| IND-11 | Operações privilegiadas | O token não exporta `forced_transfer`, `recover_balance`, `burn`, `pause`, `set_address_frozen`, `set_compliance` nem `set_identity_verifier`. O Gate não exporta `set_config`, `set_executor`, `unrevoke` nem `upgrade`. Forced e Recovery num token fixture → `UnsupportedKind`. |
| IND-12 | Transferências diretas e delegadas | **Direta:** o token não exporta `transfer`; Standard num token fixture → `UnsupportedKind`. **Delegada:** outro spender, com allowance própria e partes elegíveis → `WrongSpender`. Pelo Executor, com mandato e agente → Ok, com 1 evento. |

Em toda negativa, `with` exige rollback integral (snapshot tipado e ledger completo) e o teste exige **zero** eventos do Gate confirmados.

## 4. Cenário S5: titular único (`tests/single_holder.rs`)

*(R1-01)* Todos os eventos vêm do fluxo confirmado gravado desde a implantação, bootstrap incluído, com ordem monotônica única. Nenhuma entrada é sintética.

| Passo | Resultado |
|---|---|
| S5-01 | Bootstrap com um único titular elegível e financiado: total_supply **1000 MDA**, decimais 0, saldo 1000, allowance ao Executor **400**. Mandatos Nova (id 1) e Ember (id 2) com **cap 200** cada, mesmo principal e agentes distintos. O fluxo contém as **duas emissões reais** do bootstrap, com `expires` igual ao dos Grants. `holder2` não participa. |
| S5-02 | Nova 120, Ember 150, Nova 80: um `mandate_executed` por chamada, com `seq_after` e `amount` exigidos. |
| S5-03 | Nova +1 com 50 de allowance restantes → `CapExceeded`, **nenhum evento** (o fluxo não cresce). |
| S5-02 | Ember 50: esgota o cap de Ember e a allowance. |
| S5-01 | Emissão do id 3 (Nova, cap 200): terceiro `mandate_issued`. |
| S5-03 | Id 3 com cap livre → `Token(#101)`: a allowance é o limite ativo e é verificada antes do hook. **Nenhum evento.** |
| S5-04 | O titular revoga o id 2 → `mandate_revoked {seq: 2}`. Depois repõe 30 de allowance. |
| S5-06 | Com allowance disponível: o id 2 dá `Revoked`, distinto de falta de capacidade; o id 1, no cap, dá `CapExceeded`. Nenhum evento. |
| S5-05 | O indexador, sobre o fluxo inteiro paginado de 2 em 2, encontra **3 issued, 4 executed, 1 revoked** e 0 rejeitados. A conciliação por id cobre Grant (`expires`), `seq_after` contínuo, soma = spent, revogação terminal com `seq` = execuções e State. Executado 400 = crédito do destinatário = débito do titular. Supply 1000 constante. Allowance final 30, intocada pelas negativas. O resumo (`JOURNEY`) é derivado dos valores lidos. |

## 5. Garantias e limitações da A9-H (mantidas)

- **Inalterados.**
  - Atestação obrigatória do Executor (`exec, id, from, to, amount, corr`), válida só para a próxima sub-chamada.
  - Autorização independente do agente sobre a tupla TASK-001.
  - Pós-condição de consumo (`NotConsumed`).
  - Sem `try_`.
  - Revogação terminal.
  - Registros ausentes nunca viram padrão.
  - Configuração imutável, com quatro endereços distintos (emissor, token, Executor, Gate), verificados por seis desigualdades.
  - Ordem Gate → Executor (`WrongWiring`).
- **Os eventos não mudam nenhuma garantia.** São emitidos depois da escrita de estado, dentro da mesma invocação, e revertem com ela. Uma invocação revertida não confirma evento.
- **Limite SP-4c (RR-1).** Um Executor malicioso no endereço do Executor pode reatestar um resíduo do mesmo ledger, e isso também geraria um `mandate_executed`. Ainda precisa da assinatura válida do agente. A origem do contexto continua dependendo do código instalado: confira o hash.
- **Allowance compartilhada.** A allowance do titular é um limite econômico comum a todos os mandatos dele (S5-03, ST-10). Separar spenders não reserva saldo.
- **O que os eventos não são.** Não são anonimato (o id liga ao Grant), nem prova de origem, nem substitutos da leitura de estado. Para decisões, use as views (`state`, `grant`, `balance`, `allowance`).

## 6. Distinção entre artefatos e reprodução

| | TASK-004 (v1) | TASK-005 (v2) |
|---|---|---|
| Pacote | `dist/mandate-interfaces/v1/`, congelado. O script confere o `SHA256SUMS`. | `dist/mandate-interfaces/v2/`, gerado e regenerado byte a byte |
| Gate | `fb237fa9…` (13 712 B) | `f7871d1a…` (15 174 B) |
| Executor / token / identidade | `ceee1960…` / `60b45ce3…` / `16d7c3a9…` | idênticos |
| Fontes | Reconstruídas da árvore atual com `patch -R -E -p1 evidence/task-005-r1/task004-to-task005.diff` (19 arquivos, árvore R1); 45 arquivos conferem com `evidence/task-004-r1/sources.sha256`. Histórico: `evidence/task-005/task004-to-task005.diff` (16 arquivos) corresponde à árvore TASK-005 revisada, anterior à R1. | árvore atual (`evidence/task-005-r1/sources.sha256`; histórico: `evidence/task-005/sources.sha256`) |
| Wasm a partir das fontes | Recompilado a cada execução do script da TASK-005: **igual ao pacote v1** | build A = build B |
| ABI | `integration-tests/abi/v1` | `integration-tests/abi/v2` (+3 eventos) |
| Diff da suíte portada | `…v1.diff` (3 linhas T18) | `…v2.diff`: T18 e os custos de A3+A9/A9-H com evento. Deltas da atestação iguais; A0 inalterado. |

Comandos:

```bash
./scripts/reproduce-task-002.sh       # TASK-002 (encerrada): evidence/task-002-r1/
./scripts/build-and-test-task-005.sh  # TASK-005 + regressões TASK-004/002 + reconstrução v1: evidence/task-005-r1/
./scripts/run-task-004-on-reconstructed.sh  # script completo da TASK-004 na árvore reconstruída: evidence/task-005-r1/task004-reconstructed/
```

As saídas históricas (`evidence/task-005/`, da execução revisada antes da R1) ficam congeladas e são conferidas por `integration-tests/expected/preserved-task-005.sha256`.

O `scripts/build-and-test-task-004.sh` vale para as fontes da TASK-004, não para a árvore atual. A verificação da v1 na árvore atual é feita pelo script da TASK-005.

Etapas do `build-and-test-task-005.sh`:
- raiz de compilação nova, com `wasm-v1`, `wasm-a`, `wasm-b` e `tests`;
- offline;
- hash dos executáveis e das ferramentas;
- famílias e IDs exatos;
- paridade nativo × Wasm.

## 7. Custos (antes e depois dos eventos)

Medição local do testutils, mesma fixture e mesma sequência. Não são taxas de rede.

| Operação | v1 Wasm instr. | v2 Wasm instr. | Δ | Δ bytes de evento | Δ escritas | Δ taxa estimada |
|---|---:|---:|---:|---:|---:|---:|
| set_eligible | 856 131 | 856 131 | 0 | 0 | 0 | 0 |
| mint | 1 849 749 | 1 861 244 | +11 495 (+0,62 %) | 0 | 0 | +8 |
| approve | 958 672 | 958 672 | 0 | 0 | 0 | 0 |
| issue #1 (primeira extensão de código e instância) | 1 631 444 | 1 646 998 | +15 554 (+0,95 %) | +140 | 0 | **+2 186 553** |
| issue #2 (mesmo vencimento: recorrente) | 1 620 578 | 1 636 132 | +15 554 (+0,96 %) | +140 | 0 | +695 |
| issue #3 (vencimento + 1000) | 1 637 182 | 1 652 736 | +15 554 (+0,95 %) | +140 | 0 | +154 899 |
| execute | 4 044 703 | 4 085 118 | +40 415 (+1,00 %) | +180 | 0 | +907 |
| execute (2º id) | 4 062 468 | 4 102 883 | +40 415 (+0,99 %) | +180 | 0 | +908 |
| revoke | 982 653 | 1 003 907 | +21 254 (+2,16 %) | +136 | 0 | +680 |

- **Nativo** (código v2 contra `evidence/task-004-r1/costs.txt`): `issue` +4 730, `execute` +4 742, `revoke` +4 730 instruções. Bytes de evento iguais aos do Wasm. Escritas iguais.
- **Os valores v1 coincidem com a investigação do revisor** (`issue` 36 036 388 / 124 989 / 2 668 442). A sequência só difere em `execute`, porque aqui há três mandatos.
- **Aluguel.** O aumento no primeiro `issue` vem do aluguel do **código maior** do Gate (+1 462 bytes). Ele é pago quando o `issue` estende pela primeira vez o TTL do código e da instância (política N-06). O custo recorrente (`issue` #2) sobe só 695. Mantém-se a recomendação do revisor: planejar a manutenção dos códigos e das instâncias antes da demonstração e medir com os parâmetros reais da rede.
- **Custo de VM.** O `mint` sobe 11 495 instruções sem emitir evento do Gate: o hook `created` roda num módulo maior. Os demais contratos não mudaram.

## 8. Limitações e pendências

1. Sem Testnet ou RPC. Ficaram sem validação na rede:
   - ordem e índice reais dos eventos na meta de transação;
   - paginação de um indexador real;
   - custos e aluguel reais;
   - restauração.
   O indexador dos testes é local.
2. Na meta da rede, eventos de chamadas falhas dentro de uma transação bem-sucedida (SP-8b) não são emitidos. Isso foi observado no host local (`failed_call`) e precisa ser revalidado num ambiente de rede.
3. O `id` do mandato é público. Correlação não é anonimato.
4. O IND-10 (TTL) e a restauração são do testutils, que restaura automaticamente. O caminho de restauração exigido na rede (protocolo, operação e custo) **não foi validado** e depende do protocolo vigente e do fluxo efetivo de submissão.
5. O indexador de testes é de **laboratório**. Ele valida a semântica de vinculação a rede e contrato, a deduplicação por evento, o esquema estrito, a ordem, o checkpoint e a conciliação. Não tem persistência, RPC, tratamento de reorganização nem retenção. O hash de transação é um valor de laboratório (SHA-256 de rede, ledger e ordem). A persistência operacional e o consumo de eventos de rede pertencem à TASK-007; não copie esse indexador como consumidor real.
6. As limitações da TASK-004 continuam valendo (`docs/TASK-004-IMPLEMENTATION.md` §10):
   - relay de criação no host de teste;
   - Executor adversarial só nativo;
   - contas de teste Ed25519 de contrato;
   - sem alegação SEP-41/57 integral.

## 9. Arquivos

- **Contratos:**
  - `crates/mandate-interfaces/src/lib.rs` (eventos e `EVENT_SCHEMA_V`);
  - `contracts/mandate-gate/src/lib.rs` (três emissões).
- **Testes:**
  - novos: `integration-tests/tests/{events,independence,single_holder,resources_events}.rs`;
  - alterados: `tests/generated_clients.rs` (v2) e `tests/abi.rs` (v2 e regressão v1);
  - `integration-tests/src/harness.rs`: decodificação de eventos, indexador, `single_holder`, `wasm_dir`.
- **Referências:** `integration-tests/abi/v2/` e `integration-tests/expected/task002-ported-vs-reference.v2.diff`.
- **Scripts:** `scripts/build-and-test-task-005.sh`, `scripts/lib/make-task004-to-task005-diff.sh` e, desde a R1, `scripts/run-task-004-on-reconstructed.sh`.
- **Pacote:** `dist/mandate-interfaces/v2/`.
- **Evidência:** atual em `evidence/task-005-r1/`, inclusive `task004-to-task005.diff` (19 arquivos). Histórica em `evidence/task-005/`, com o diff anterior (16 arquivos).
- **Documentação:** `docs/TASK-005-IMPLEMENTATION.md` e `docs/TASK-005-CONTRACT-INTERFACES.md`.

TASK-005_READY_FOR_REVIEW
