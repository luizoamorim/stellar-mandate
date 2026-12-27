# TASK-002 — Fase 2 — Implementação A9-H

Estado: **TASK-002_PHASE_2_READY_FOR_REVIEW**
Base: `97a9c6a` · Branch: `feat/task-002-router-atomicity`
Autorização: parecer do revisor independente, `PHASE_2_APPROVED_WITH_CONDITIONS` (decisões G1–G8)

Restrições cumpridas:
- sem commit, push, merge ou deploy;
- sem financiamento de contas e sem alteração do GitHub Project;
- `web/` intocado e nenhum acesso a outros projetos;
- spike `spikes/task-002-a9h/` e `docs/TASK-002-DESIGN.md` byte a byte idênticos, com hashes verificados pelo script;
- `Cargo.lock` inalterado (`9a069aeb…2815`).

> **Escopo da evidência.** Tudo aqui é **execução local** (testutils do soroban-sdk 28.0.0, contratos nativos, sem Wasm). Não há evidência de Testnet. Os itens que dependem de infraestrutura estão na §10.

---

## 1. Resumo

| Item | Resultado |
|---|---|
| Implementação | `src/gate.rs` e `src/executor.rs`. Compilam fora de `cfg(test)`, em `no_std` (`cargo build --locked --lib`). |
| Superfície do Executor | `__constructor(gate)` e `execute`. Sem `x_*`, sem `Config.attest`, sem setter, sem upgrade, sem `try_`. |
| Testes | **50/50**: 16 originais portados, sendo 6 assinados, que também rodam separados (T02), mais 34 da Fase 2. |
| Evidência | `evidence/task-002-phase2/results.txt`: 202 linhas, com 129 `ROW` e 13 `REGR`. |
| HIGH-01 | Corrigido para Executor honesto ou defeituoso, com regressões contra A0 (`97a9c6a`) e A3+A9 (§7). O limite para Executor **malicioso** é reconhecido como premissa (G2, N-01). |
| Custo real da atestação | **+25 547 instruções (+2,37 %)**: emissão +21 404, verificação +4 143. Zero escritas extras e +18 stroops na estimativa de taxa. O "+0,40 %" do spike media só a verificação (N-02). |
| Reprodução | `scripts/reproduce-task-002.sh`. Falha com status ≠ 0 se qualquer `cargo` falhar, o que foi verificado com falha injetada (N-08). |

## 2. Implementação

### 2.1 Arquivos

| Arquivo | Natureza | Conteúdo |
|---|---|---|
| `src/gate.rs` | **definitivo** | Gate: tipos, erros, política de TTL, funções internas e o contrato `Gate` |
| `src/executor.rs` | **definitivo** | Executor: inicialização com conferência de ligação, `run` e o contrato `Executor` |
| `src/lib.rs` | definitivo | `#![cfg_attr(not(test), no_std)]`, módulos e reexports. Todo o resto é `cfg(test)` |
| `src/fixtures.rs` | teste | Token OZ RWA (facade), Identity (agora com erro tipado), `predict`, `deploy_pair` |
| `src/tests.rs`, `src/signed.rs` | teste | Os 16 cenários da TASK-001, portados com diff mínimo (§4, T01) |
| `src/phase2/*` | teste | Harness, baselines (`a0.rs`, `baseline.rs`), Executor adversarial (`adversary.rs`), testes |
| `scripts/reproduce-task-002.sh` | procedimento | Reprodução com verificação de status (N-08) |
| `evidence/task-002-phase2/` | evidência | Logs sanitizados, `results.txt`, versões, hashes, diff A0 |

### 2.2 Fluxo (único caminho operacional)

```
Executor.execute(id, from, to, amount) -> corr
  corr  = prng()                                  # nonce de correlação
  Gate.stage(id, from, to, amount, corr)          # só o Executor; grava Ctx(from,to) temporário
  authorize_as_current_contract(Gate.transferred(exec, id, from, to, amount, corr))
  Token.transfer_from(executor, from, to, amount) # OZ RWA
    -> Gate.transferred(...)                      # hook de compliance
         take_context        token, kind=Delegated(executor), Ctx existe, mesmo ledger, mesmo amount; remove Ctx
         require_attestation  executor.require_auth_for_args(exec, id, from, to, amount, corr)   [incondicional]
         settle               Grant/State, par, revogação, expiração, cap (checked), seq (checked),
                              agent.require_auth_for_args(move, token, executor, id, seq, from, to, amount)
  Gate.ctx(from, to) == None, senão Executor::NotConsumed
```

- Sem `try_`: qualquer falha reverte a invocação inteira.
- Um chamador externo que use `try_execute` recebe o rollback da sub-chamada inteira, sem resíduo (R-2).

### 2.3 Garantias, já corrigidas (N-01)

| Garantia | Vale? | Evidência |
|---|---|---|
| Um `Ctx` só é consumido num frame em que o Executor configurado atestou **exatamente** `(id, from, to, amount, corr)` antes da sua próxima sub-chamada | Sim | SP-2, SP-3, SP-5, T10 |
| O `Ctx` consumido foi preparado **na mesma invocação** | **Não garantido pelo Gate.** O Executor pode emitir atestação nova para um contexto anterior (SP-4c, R-5) | SP-4c |
| O Executor definitivo nunca deixa `Ctx` residual | Sim, por construção (all-or-nothing, sem `try_`) | R-2, T17 |
| Um `Ctx` de outro ledger nunca é consumido, nem por Executor malicioso | Sim | SP-4e, SP-9 |
| Nenhum fundo se move sem a assinatura do agente sobre a tupla da TASK-001 | Sim, com Executor honesto, defeituoso ou malicioso | SP-7, SP-9, C-SEQ |

**Premissa de confiança (G2, G3).** A origem do contexto é uma propriedade do **código** do Executor que está no endereço gravado na `Config`, e não algo verificável pelo Gate. Essa premissa se sustenta porque:
- o Executor é mínimo;
- não tem upgrade (sem `update_current_contract_wasm`, verificado estaticamente em T18);
- o endereço dele é fixado no construtor do Gate, que não tem setter.

Um Executor malicioso nesse endereço pode:
- consumir um resíduo no mesmo ledger, mas **ainda precisa de uma assinatura válida do agente** para aquela tupla e aquele `seq`;
- censurar todas as operações.

Ele não consegue criar autorizações do agente.

### 2.4 Inicialização sem janela aberta (N-04, G7)

A dependência circular Gate↔Executor é resolvida com **endereço determinístico e construtores**:
1. `exec = deployer.with_address(deployer, salt).deployed_address()`. O endereço é calculado pelo host a partir do par (deployer, salt), antes do deploy.
2. `Gate::__constructor(Config{issuer, token, executor: exec})`. A config é validada (endereços distintos, senão `InvalidConfig` #18) e não tem setter.
3. `Executor::__constructor(gate)` no endereço `exec`. Ele lê `Gate.config()` e exige `config.executor == self` (senão `WrongWiring` #902). Depois grava `gate` e `token` da própria config.

Não existe `init` nem `set_gate`. Construtores não são reinvocáveis (T18). Nos testes, o passo 3 usa `register_at(exec, …)` no endereço calculado no passo 1. Na rede, ele seria `deploy_v2` com o mesmo deployer e o mesmo salt, o que **não foi executado** (sem deploy).

### 2.5 Armazenamento e TTL (N-06)

| Entrada | Storage | Criação | TTL |
|---|---|---|---|
| `Config` | instance | construtor | Estendida no `issue` até o maior horizonte emitido |
| `Grant(id)`, `State(id)` | persistent | **juntas**, só no `issue` | `ttl_target = min(expires − now + TTL_MARGIN, max_ttl)`, com `TTL_MARGIN = 17 280` (≈ 1 dia) |
| `Ctx(from, to)` | temporary | `stage` | Mínimo da rede. A correção **não depende** do TTL (atestação + ledger) |

**Política:**
- **Sem estado padrão.** `Grant` ausente gera `UnknownMandate` e `State` ausente gera `NoState`, em `execute`, `stage` e `revoke`.
- **Sem reinicialização.** `issue` rejeita o id com `AlreadyIssued` se `Grant` existe e com `StateExists` se `State` existe sem `Grant`. Vale também para entradas arquivadas, porque arquivamento não é ausência (T12).
- **Revogação terminal.** `State.revoked` só vai de `false` para `true`. O `settle` preserva o campo (`..st`), e não existe caminho reverso. Isso sobrevive a manutenção de TTL, arquivamento e restauração (T13, T14).
- **Mandatos longos.** Quando `expires − now + margem > max_ttl`, o mandato é **aceito** e o TTL inicial fica limitado a `max_ttl` (T14). Para não arquivar, é preciso manutenção externa via `ExtendFootprintTTLOp`, que é permissionless e não exige função no contrato. Se a entrada arquivar, a restauração devolve o valor persistido. É uma questão de liveness e de aluguel, não de segurança.
- **Allowance do OZ.** É temporária e limitada a `max_ttl`. Em mandatos longos, o holder precisa renová-la (observado em T14).
- **Sem função de manutenção no Gate.** A decisão mantém a superfície mínima. A operação de protocolo basta.

### 2.6 Identificadores separados (G6)

| Identificador | Quem gera | Onde vive | Para que serve | Evidência |
|---|---|---|---|---|
| `seq` do mandato | Gate | `State(id).seq` e tupla assinada | Ordem e anti-replay **por mandato** | G6, SP-9 (`seq` errado gera `Auth(nova)`), T08 (ids independentes) |
| Nonce de credencial | Agente (signatário) | Host (AddressV2), **por endereço** | Anti-replay da entrada | G6: o nonce 7001 reusado com `seq` correto gera `Auth(nova)`. SP-8 mostra que o rollback devolve o nonce. |
| `corr` (correlação) | Executor (`prng`) | `Ctx.corr`, atestação, `State.last_corr` | Associar o contexto à operação. **Não** é assinado pelo agente | SP-1 (`corr` = `last_corr`), SP-2 (`corr+1` gera `Auth(executor)`), SP-4d |

A tupla do agente é a mesma da TASK-001 (G5): `(move, token, spender=executor, id, seq, from, to, amount)`. Só o spender mudou, de Router para Executor.

### 2.7 Erros tipados

- **`GateError`:**
  - 1–16 como no spike: `WrongToken`, `UnsupportedKind`, `WrongSpender`, `NoContext`, `StaleContext`, `ContextMismatch`, `UnknownMandate`, `NoState`, `PairMismatch`, `Revoked`, `Expired`, `CapExceeded`, `InvalidAmount`, `Overflow`, `AlreadyIssued`, `InvalidMandate`;
  - novos: **17 `StateExists`** e **18 `InvalidConfig`**.
- **`ExecError`:** 901 `NotConsumed` e **902 `WrongWiring`**.
- **`issue`:** ganhou validação contra agente igual ao token, ao Executor ou ao Gate. O host autoriza esses endereços implicitamente como invoker nesse fluxo, então um mandato assim seria auto-autorizado. Também rejeita `principal == payee` (N-03).

## 3. Como ler a evidência (N-07)

| Prefixo | Natureza | Exemplo |
|---|---|---|
| `CALL` | **Evento de host observado** (`fn_call`/`fn_return` dos eventos de diagnóstico) | SP-1, SP-8a |
| `AUTH` | **Autorização de conta observada** (`Env::auths()`) | SP-1: só Nova |
| `EXPECT` | **Atestação esperada por construção.** O host não expõe trackers de invoker; isto **não** é observação | SP-1 |
| `DIFF` | **Evidência diferencial**: mesma fixture e mesma assinatura, só um fator muda | SP-2, SP-3, SP-5 |
| `ROW` | Caso com causa observada (erro tipado, `Auth(endereço)`, `Token(#código)`, `Identity(#1)`, `Caller(#777)`) | — |
| `REGR` | Mesma sequência na baseline e no A9-H | §7 |
| `COST`/`DELTA` | Recursos medidos no testutils | §8 |
| `EVID` | Observação auxiliar (TTL, nonces) | — |

- **Causa raiz.** É o primeiro evento de diagnóstico de erro da invocação raiz. Erros de contrato são atribuídos ao contrato que os emitiu, e erros de auth ao endereço que aparece no evento.
- **Toda rejeição** exige um snapshot integral idêntico ao anterior. O snapshot cobre:
  - saldos de 4 contas;
  - 2 allowances;
  - `Grant` e `State` dos ids 1–6;
  - 3 contextos.

## 4. Matriz T01–T20

| T | Critério | Situação | Teste(s) | Observação |
|---|---|---|---|---|
| T01 | 16 cenários originais | ✅ 16/16 | `tests::*` (10), `signed::*` (6) | Ver o mapeamento do port abaixo. Estados finais idênticos: `[850,150,250,100,50,2,1]` e `[800,200,200,100,100,2,2]`. |
| T02 | Seis assinados, separadamente | ✅ 6/6 | `cargo test --lib signed::` | Log `signed6.log`. Linhas `revoked=false holder=800 allowance=200` e `revoked=true holder=850 allowance=250`. |
| T03 | SP-1 a SP-5 com causas | ✅ | `phase2::sp::sp1…sp5` | Gate definitivo. Variantes defeituosas via `ExecAdv`. Causas iguais à coluna A9-H do spike. |
| T04 | Regressões do HIGH-01 contra baseline | ✅ | `phase2::regress::r1…r5` | §7 |
| T05 | SP-7: agente incorreto, ausência, estado | ✅ | `sp7_agent_authorization_independent` | Agente errado, sem agente, spender, destino ou signatário errados: todos `Auth(nova)`. Sem atestação: `Auth(executor)`. Só atestação: `Auth(nova)`. |
| T06 | SP-8: autorização validada antes do rollback e nova tentativa | ✅ | `sp8_validated_authorization_then_rollback_and_retry` | (a) Falha na raiz: `CALL` mostra `__check_auth` de Nova retornando e `execute` retornando, depois `Caller(#777)`. A mesma entrada funciona de novo e o replay falha. (b) Falha numa sub-chamada `try_`: a raiz confirma, o estado fica intacto e a mesma entrada funciona. |
| T07 | SP-9: mudança de ledger e autorizações cruzadas | ✅ | `sp9_ledger_change_and_cross_authorizations` | A credencial vale entre ledgers, o contexto não. Um malicioso em L+1 recebe `StaleContext`. Entradas cruzadas entre mandatos, `seq`, Gate e spender: todas rejeitadas. |
| T08 | Dois mandatos equivalentes do mesmo agente | ✅ | `t08_…` | Ids distintos com termos iguais. A entrada de um não serve para o outro. `seq`, `cap` e `corr` são independentes. |
| T09 | Dois titulares distintos | ✅ | `t09_…` (A9-H e A9-H/adv) | Pares, saldos e allowances isolados. O resíduo de um holder não afeta o outro. |
| T10 | Dois stagings antes do consumo | ✅ | `t10_…` | O segundo sobrescreve. Atestar o sobrescrito gera `Auth(executor)`. Mover o valor sobrescrito gera `ContextMismatch`. |
| T11 | Ausência assimétrica de Grant/State | ✅ | `t11_…` | `execute`, `revoke` e `issue` em cada lado: `NoState`, `UnknownMandate`, `AlreadyIssued` ou `StateExists`. |
| T12 | Sem reinicializar State | ✅ | `t12_…` | Em uso, com termos novos, revogado, `State` órfão e arquivado: todos rejeitados. `State` preservado. |
| T13 | Revogação após manutenção ou restauração | ✅ (restauração no testutils) | `t13_…` | Revogar de novo é idempotente. Após manutenção e após o TTL: `Revoked`. |
| T14 | Mandato acima do horizonte de TTL | ✅ (testutils) | `t14_…` | Com `max_ttl` = 10 000 e `expires` a +50 000: TTL limitado ao máximo, depois manutenção, depois Ok, depois arquivamento com valor preservado, depois revogado. |
| T15 | Pause, freeze, identidade, saldo, allowance | ✅ | `t15_…` | `#1000` EnforcedPause, `#302` AddressFrozen (holder e payee), `#303` congelamento parcial, `Identity(#1)`, `#303` saldo, `#101` allowance (inclusive compartilhada). |
| T16 | Rollback com e sem contexto anterior | ✅ | `t16_…` | Sem contexto, o contexto continua `None`. Com contexto (semeado ou residual), o contexto é **restaurado** e não apagado. |
| T17 | Falha fechada sem callback | ✅ | `t17_…` | `Executor::NotConsumed`. O stage é revertido. |
| T18 | Sem superfície experimental | ✅ | `surface::t18_static_surface`, `t18_runtime_surface` | Lista exata de funções exportadas. Ausência de `x_*`, `attest:`, `set_gate`, upgrade, `try_`, `mock`, `as_contract`, `cfg(test)` e `Pending`. Hook com atestação incondicional. 20 nomes experimentais ou de reconfiguração dão `Error(Context, MissingValue)`. Construtores não são reinvocáveis. |
| T19 | Custos contra baseline sem emissão | ✅ (nativo) | `cost::t19_*` | §8. A medição em Wasm depende de infraestrutura (§10). |
| T20 | Evidência reproduzível, versões, limitações | ✅ (local) | script | §9 e §10. Testnet pendente. |

**Mapeamento do port (T01):**

| Mudança | Original | Fase 2 |
|---|---|---|
| Contratos e ligação | `Router(token)` + `as_contract(router, set gate)` | `deploy_pair` (§2.4) |
| Spender, allowance e tupla do agente | `router` | `exec` |
| Pós-sucesso | `seen(id) == router` | `state(id).last_corr == corr` retornado por `execute` |
| Ausência de pendência | `!pending()` | `ctx(holder, to) == None` |
| Leitura de consumo | `spent(id)` / `seq(id)` | `state(id).spent` / `.seq` |
| Chave de elegibilidade | `Key::Eligible` | `IdKey::Eligible` |

- Nenhuma asserção de valor foi alterada.
- `same_spender_two_agents_selective_revocation`: `seen(1) == seen(2)` virou `last_corr(1) ≠ last_corr(2)`. O spender compartilhado continua garantido pelo Gate (`WrongSpender`).

## 5. Achados N-01 a N-08

| N | Severidade | Situação | O que foi feito | Evidência |
|---|---|---|---|---|
| N-01 | HIGH | ✅ Corrigido (documentação e premissa) | A garantia de origem foi reescrita (§2.3): a atestação prova escopo de frame, **não** origem. O limite é formalizado como premissa G2/G3. Errata no adendo e no relatório do spike. | SP-4c, R-5, SP-9 (o limite cai no ledger seguinte) |
| N-02 | MEDIUM | ✅ Corrigido | Baseline `A3+A9/base` com `ExecA3` (sem `authorize_as_current_contract`) e `GateA3` (sem `require_attestation`), compondo as **mesmas** funções internas. Custo decomposto em emissão e verificação. | §8 |
| N-03 | MEDIUM | ✅ Corrigido | `issue` rejeita `Grant` existente (`AlreadyIssued`) **e** `State` existente (`StateExists`), além de agentes reservados e `principal == payee`. | T11, T12, `n03_issue_validation` |
| N-04 | MEDIUM | ✅ Corrigido | Sem inicialização aberta. Endereço determinístico, construtores e conferência `config.executor == self`. | `n04_…` (Ok, #902, #18), T18 |
| N-05 | MEDIUM | ✅ Corrigido | Rollback com e sem contexto anterior (T16). Dois stagings consecutivos (T10). Rollback depois de autorização validada (SP-8). | T10, T16, SP-8 |
| N-06 | MEDIUM | ✅ Corrigido (testutils) | Política §2.5: mandatos longos, manutenção externa, restauração com valor, revogação terminal. | T12, T13, T14 |
| N-07 | LOW | ✅ Corrigido | Prefixos `CALL`, `AUTH`, `EXPECT` e `DIFF` separados (§3). | SP-1, SP-2, SP-3, SP-5 |
| N-08 | LOW | ✅ Corrigido | Novo script: cada `cargo` roda sem pipe e com status verificado. O spike é reexecutado para um diretório novo e comparado. `run-spike.sh` foi preservado e marcado como substituído. | `evidence/task-002-phase2/n08-check.txt`: novo script com `exit=1` e antigo com `exit=0` para a mesma falha injetada |

## 6. Condições C01–C12 (§15.1–§15.12 do adendo, na mesma ordem)

| C | Condição | Situação na Fase 2 | Evidência |
|---|---|---|---|
| C01 | Validade de ledger × escopo de invocação | Ambas implementadas, independentes, com causas distintas | SP-4e e SP-9 (`StaleContext`); SP-2, SP-3, SP-5 e T10 (`Auth(executor)`) |
| C02 | Isolamento persistente, de autorização e de recuperabilidade | Mantidos. O `Ctx(from,to)` continua compartilhado por mandatos do mesmo par (transitório) | T08, T09, SP-7, SP-9, SP-4f, R-1, T16 |
| C03 | Saldo e allowance compartilhados | Não objetivo declarado. Observado como `Token(#101)` | T15 |
| C04 | Grant/State ausentes | Nunca viram estado padrão, inclusive no caso assimétrico | T11 |
| C05 | TTL, arquivamento e restauração | Política §2.5. Restauração só no testutils | T12, T13, T14, C-TTL |
| C06 | Revogação, consumo e sequência | Revogação terminal e idempotente. `seq`, credencial e `corr` separados | T13, G6, SP-8, signed |
| C07 | Rollback com resíduo | Regra "estado idêntico ao anterior, inclusive o contexto" aplicada a **todas** as rejeições | T16, `with()` |
| C08 | Autorização anterior × intenção anterior | Uma entrada anterior válida é aceita com contexto novo. Um contexto anterior não é consumido sem atestação do frame, nem em outro ledger | SP-4d, SP-9, SP-8 |
| C09 | Valores positivos e aritmética verificada | `checked_add` em `spent` e `seq`. `amount > 0`. Validação no `issue` | C-POS, N-03 |
| C10 | Qualificação das medições | Baseline corrigida. Métricas robustas separadas das dependentes do testutils | §8 |
| C11 | Pares incompatíveis | `PairMismatch`, `NoContext`, `ContextMismatch` | C-PAIR, C-AMT, T09 |
| C12 | Matriz atualizada | Esta §4 substitui a §15.12. Os itens antes marcados "Fase 2" foram cobertos: I-9 em T09, A-3 em T15, R-3 em T18 | §4 |

## 7. Regressões do HIGH-01 (T04)

Mesma sequência em cada variante. A baseline precisa falhar, e o A9-H precisa conter a falha.

| Id | Caso | Baseline | A9-H |
|---|---|---|---|
| R-1 | Resíduo do id 2 seguido de `execute` válido do id 1 (P1, DoS global) | **A0:** rejeitado, `panic 'assertion failed: !s.has(&KeyA0::Pending)'` | A9-H/adv: **Ok** |
| R-2 | Falha engolida (P2) | **A0:** `Ok(false)`, `pending=true` (resíduo confirmado) | A9-H definitivo com chamador que faz `try_execute`: `Ok(false)`, **sem contexto** |
| R-3 | Consumir o resíduo de uma falha engolida, sem stage (P3, SP-4g) | **A0:** Ok · **A3+A9/adv:** Ok | A9-H/adv: **`Auth(executor)`** |
| R-4a | T2 no mesmo ledger: transfer sem stage e sem atestar (SP-4a) | **A3+A9/adv:** Ok | **`Auth(executor)`** |
| R-4b | T2: atesta com `corr` novo, sem stage (SP-4b) | **A3+A9/adv:** Ok | **`Auth(executor)`** |
| R-5 | Executor **malicioso** atesta o resíduo (SP-4c) | A3+A9/adv: Ok | **Ok: limite reconhecido** (N-01). Exige a assinatura de Ember. Em L+1 dá `StaleContext` (SP-9). |

- **A0** é a cópia de `src/lib.rs@97a9c6a`, linhas 12–181, com renomeações e um Router com métodos `DEFEITUOSO` acrescentados. A comparação textual está em `evidence/task-002-phase2/a0-vs-97a9c6a.diff`.
- **A3+A9** usa as mesmas funções internas do Gate e do Executor definitivos, menos a atestação.

## 8. Benchmark corrigido (T19, N-02)

**Condições:**
- testutils, contratos **nativos** e mesma fixture;
- `execute` honesto do id 1 (50), assinatura real do agente;
- a taxa é a estimativa `cost_estimate().fee()` do SDK, com a tabela de mainnet de 2026-07-10 embutida.

| Cenário | Variante | Instruções | Memória (B) | `write_entries` | `write_bytes` | Taxa est. (stroops) |
|---|---|---:|---:|---:|---:|---:|
| 2 mandatos | A0 (`97a9c6a`) | 996 440 | 121 453 | 5 | 1 692 | 198 769 |
| 2 mandatos | **A3+A9/base** (sem emissão nem verificação) | 1 076 718 | 133 116 | 6 | 872 | 37 610 |
| 2 mandatos | A3+A9/emit (só emissão) | 1 098 122 | 135 174 | 6 | 872 | 37 625 |
| 2 mandatos | **A9-H** | **1 102 265** | 135 462 | 6 | 872 | 37 628 |
| 52 mandatos | A0 | 3 058 126 | 861 953 | 5 | **15 492** | 212 004 |
| 52 mandatos | A3+A9/base | 1 563 143 | 405 116 | 6 | 872 | 37 951 |
| 52 mandatos | A9-H | 1 588 690 | 407 462 | 6 | 872 | 37 969 |
| 2 + 100 não relacionadas | A0 | 1 269 941 | 250 653 | 5 | 1 692 | 198 960 |
| 2 + 100 não relacionadas | A3+A9/base | 1 393 315 | 269 116 | 6 | 872 | 37 832 |
| 2 + 100 não relacionadas | A9-H | 1 418 862 | 271 462 | 6 | 872 | 37 850 |

**Decomposição da atestação.** O delta é constante nos três cenários:

| Componente | Instruções | % sobre a base (2 / 52 / +100) |
|---|---:|---|
| Emissão (`authorize_as_current_contract` no Executor) | +21 404 | 1,99 / 1,37 / 1,54 |
| Verificação (`require_auth_for_args` no Gate) | +4 143 | 0,38 / 0,27 / 0,30 |
| **Atestação completa** | **+25 547** | **2,37 / 1,63 / 1,83** |

- **Outros recursos:** memória +2 346 B, escritas +0, bytes escritos +0, taxa estimada +18 stroops.
- **O "+0,40 %" do spike** comparava A9-H com uma variante que **já emitia** a atestação. Ele media só a verificação e não deve ser apresentado como custo completo.
- **Robustez das métricas.** `write_entries` e `write_bytes` são robustos e constantes no A9-H. Instruções e memória crescem com o tamanho do ledger de teste, inclusive com entradas que a transação não toca (artefato do testutils, §15.10). Elas só servem para comparação relativa sob a mesma fixture.
- **Taxa do A0.** É ≈ 5× maior porque a A0 regrava a instância inteira (todos os grants, spent, seq): 1 692 B com 2 mandatos e 15 492 B com 52. Esse é o mesmo efeito O(n) da Fase 1.
- **Não comparar com o spike.** O A9-H aqui (1,10 M) não é diretamente comparável ao do spike (1,03 M). A fixture mudou (holder2, mais contas, `TokenClient`), e a comparação válida é só dentro da mesma tabela.

**Outras operações (A9-H):**

| Operação | Instruções | `write_entries` | `write_bytes` | Taxa est. |
|---|---:|---:|---:|---:|
| `issue` | 1 126 630 | 4 | 692 | 124 643 |
| `revoke` | 548 448 | 2 | 288 | 11 438 |
| `issue` na A0 | 1 061 137 | 3 | 1 288 | 288 140 |

## 9. Reprodução independente

```
./scripts/reproduce-task-002.sh
```

Pré-requisitos: Rust 1.100.1 e Cargo. A primeira execução baixa dependências do crates.io; não precisa de conta, rede Stellar, wallet nem chave.

**O que o script faz:**
1. Confere os hashes SHA-256 de 10 arquivos preservados (spike, design original, `results.txt` da raiz, `Cargo.lock`).
2. Grava as versões (`versions.txt`): soroban-sdk 28.0.0, soroban-env-host 28.0.2, stellar-tokens 0.8.0 e stellar-contract-utils 0.8.0, com o hash do lock.
3. Roda `cargo build --locked --lib`, o código definitivo sem testes.
4. Roda a suíte completa e exige 50 testes passando.
5. Roda T01 (`tests:: signed::`) e exige 16.
6. Roda T02 (`signed::`) separadamente e exige 6.
7. Roda `phase2::` com `--nocapture`, exige 34 e extrai `results.txt`.
8. Reexecuta o spike para `spike-rerun-results.txt` e compara com o `results.txt` histórico. A única diferença permitida é a linha de tempo.
9. Gera o diff da A0 contra `97a9c6a`.

**Regras de execução:**
- Cada `cargo` roda **sem pipe** e tem o status verificado.
- Os filtros só leem logs de execuções que passaram.
- Os logs são sanitizados (sem caminhos locais).
- Qualquer falha gera `FAIL:` e status ≠ 0.
- A execução de referência terminou com `OK: todas as verificações passaram`.

**Comandos individuais:**
```
cargo test --locked --lib -- --test-threads=1                          # 50
cargo test --locked --lib signed:: -- --nocapture --test-threads=1     # T02, 6
cargo test --locked --lib phase2:: -- --nocapture --test-threads=1     # Fase 2, 34
```

- **Determinismo.** As chaves Ed25519 são aleatórias e não aparecem na saída. O PRNG do testutils é determinístico, então `results.txt` é estável entre execuções.
- **Pânicos esperados.** O teste `n04_…` imprime dois pânicos de construtor de propósito: eles são capturados com `catch_unwind` e o teste passa.

## 10. Limitações e dependências de infraestrutura

| Item | Situação | Depende de |
|---|---|---|
| **Testnet** | Nada foi executado em rede. Ordenação real de transações, mempool e "mesmo ledger" entre transações distintas **não** foram exercitados (aqui são invocações raiz consecutivas). | Contas de Testnet e deploy, não autorizados nesta fase |
| **Wasm** | Contratos nativos. O SDK 28 exige `stellar contract build` (stellar-cli ≥ 25.2) para Wasm, e o crate tem dois contratos no mesmo cdylib (exports conflitantes). | Dividir em crates por contrato e fazer o build Wasm. Os custos de VM, leitura de código e tamanho de transação **não** estão medidos. |
| Arquivamento e restauração | O comportamento observado é o do testutils (valor devolvido após o TTL). A restauração automática do protocolo ≥ 23 e o `RestoreFootprintOp` não foram exercitados. | Testnet |
| Verificação do código no endereço do Executor | A conferência `config.executor == self` só roda se o código certo estiver em `exec`. É preciso verificar, depois do deploy, que o hash Wasm no endereço é o revisado. | Deploy |
| Dispatcher de compliance OZ | O Gate é o compliance **único** do token. Os tipos `Standard`, `Forced` e `Recovery` continuam rejeitados (`UnsupportedKind`): transferências forçadas pelo emissor seriam bloqueadas. | Integração com o dispatcher (R-3 do desenho original), fora do escopo |
| Identidade | É uma fixture com lista de elegíveis, não um registro real. | — |
| Pausa | A chave `Paused` do OZ foi redeclarada localmente para não alterar o `Cargo.lock`. A equivalência é validada pela causa observada (#1000). | — |
| Atribuição de causa | Depende do formato textual dos eventos de diagnóstico do env-host 28.0.2. | Reverificar em upgrade |
| PRNG | Determinístico no testutils. Na rede, a semente é por transação (não verificado aqui). | Testnet |

## 11. Riscos residuais

| # | Risco | Severidade | Mitigação / premissa |
|---|---|---|---|
| RR-1 | Executor malicioso no endereço configurado: consome um resíduo no mesmo ledger (SP-4c) ou censura | Média | Não move fundos sem a assinatura do agente. O definitivo não gera resíduo. Sem upgrade. Verificar o hash do código depois do deploy (§10). |
| RR-2 | Deployer que controla (deployer, salt) implanta outro código no endereço do Executor | Média | Mesma verificação de hash. O endereço deriva de deployer + salt e só o deployer implanta ali. |
| RR-3 | Admin do token troca o compliance (remove o Gate) | Inerente ao RWA | Premissa de emissor confiável, já existente (freeze, pause, forced). |
| RR-4 | Chaves dos agentes. Uma entrada é bearer até `signature_expiration_ledger` e `seq` | Média | Janelas curtas. Revogação pelo holder. Consumo de `seq`. |
| RR-5 | Allowance e saldo compartilhados entre mandatos do mesmo holder | Baixa | Não objetivo declarado (C03). O holder dimensiona a allowance. A4 resolveria. |
| RR-6 | Mandatos longos sem manutenção arquivam e cobram restauração | Baixa (liveness/custo) | Política §2.5. Correção preservada. |
| RR-7 | Mudança de semântica do host (escopo do tracker de invoker, reentrada) | Média | Versões fixadas (`--locked`). Repetir SP-2, SP-3 e SP-5 a cada upgrade. |
| RR-8 | Custos nativos subestimam a rede | Baixa | Só comparação relativa. Wasm pendente. |
| RR-9 | `Forced`/`Recovery` bloqueados com o Gate como compliance único | Funcional | Dispatcher (fora do escopo). |

## 12. Errata do spike e do adendo

- **N-01.** O relatório do spike (§4, objetivo 6) e o adendo (§15.2 e §15.8, "o contexto vale apenas dentro do frame que o preparou") superestimam a garantia. O correto: *o contexto só é consumido dentro de um frame em que o Executor o atestou; nada liga esse frame ao que o preparou*. A origem é premissa sobre o código do Executor.
- **N-02.** O "+0,40 % / +4 143 instruções" do spike (relatório §3 e adendo §15.10) é **só a verificação**. O custo completo da atestação, com a mesma fixture da Fase 2, é **+25 547 instruções (+2,37 %)**.
- **N-08.** `spikes/task-002-a9h/run-spike.sh` mascara falhas do `cargo test` (status do pipe = status do `grep`). Ele foi preservado como evidência e substituído por `scripts/reproduce-task-002.sh`.

Os documentos originais ganharam só uma nota de errata no topo, que aponta para esta seção. O conteúdo deles não foi alterado.

## 13. Arquivos

| Arquivo | Mudança |
|---|---|
| `Cargo.toml` | soroban-sdk e stellar-tokens também como `[dependencies]` (mesmas versões; o lock não mudou) |
| `src/lib.rs` | Reescrito: módulos e reexports. O Gate e o Router antigos saíram (estão em `src/phase2/a0.rs` como baseline) |
| `src/gate.rs`, `src/executor.rs` | Novos (definitivos) |
| `src/fixtures.rs` | Novo (teste) |
| `src/tests.rs`, `src/signed.rs` | Port mínimo (§4) |
| `src/phase2/` | Novo: `mod.rs`, `a0.rs`, `a0lab.rs`, `adversary.rs`, `baseline.rs`, `sp.rs`, `regress.rs`, `conditions.rs`, `surface.rs`, `cost.rs` |
| `scripts/reproduce-task-002.sh` | Novo |
| `evidence/task-002-phase2/` | Novo (gerado pelo script, mais `n08-check.txt`) |
| `README.md` | Atualizado para a Fase 2 |
| `docs/TASK-002-PHASE2-REPORT.md` | Este relatório |
| `docs/TASK-002-DESIGN-ADDENDUM.md`, `docs/TASK-002-SPIKE-REPORT.md` | Só uma nota de errata no topo |
| Sem mudança | `web/`, `results.txt` (TASK-001), `docs/TASK-002-DESIGN.md`, `spikes/task-002-a9h/*`, `Cargo.lock` |

---

TASK-002_PHASE_2_READY_FOR_REVIEW
