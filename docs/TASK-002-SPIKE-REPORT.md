# TASK-002 — Fase 1C — Relatório do spike A9-H

Estado: **SPIKE_READY_FOR_REVIEW** · Base: `97a9c6a` · Branch: `feat/task-002-router-atomicity`

> **Errata (Fase 2).** N-01: a garantia de origem do contexto estava superestimada. N-02: o "+0,40 %" mede só a verificação; a atestação completa custa +2,37 %. N-08: `run-spike.sh` mascara falhas. Ver `docs/TASK-002-PHASE2-REPORT.md` §12. O restante deste documento está inalterado.

Nomenclatura (alinhada ao parecer do revisor independente):

| Nome | Significado |
|---|---|
| **A9** | Executor controlado pelo emissor como spender compartilhado (chamado "A5" no pedido original) |
| **A9-H** | A3 + A9 + atestação do Executor com escopo de frame |
| **A3+A9** | O mesmo desenho, sem a atestação |

Escopo: só o spike SP-1 a SP-6 e as condições do parecer. A Fase 2 continua bloqueada. Contratos e testes originais intactos. Não houve commit, push nem deploy.

---

## 1. Ambiente e reprodução

- **Crate isolado:** `spikes/task-002-a9h/` (`[workspace]` próprio, `target/` próprio, ignorado pelo `.gitignore`).
- **Versões:** o `Cargo.lock` é idêntico ao da raiz, exceto pelo nome do pacote (`diff` registrado: só a linha 1136). Isso fixa soroban-sdk 28.0.0, soroban-env-host 28.0.2 e stellar-tokens 0.8.0. Rust 1.100.1.
- **Comando:** `spikes/task-002-a9h/run-spike.sh`, que roda `cargo test --locked --lib -- --nocapture --test-threads=1` e gera `results.txt`.
- **Resultado:** **16 testes, 16 aprovados**, 90 linhas `ROW`, cada caso executado nos dois modos. Duas rodadas consecutivas deram saída idêntica, exceto o tempo.
- **Regressão da raiz:** `cargo test --locked --lib` na raiz continua com 16/16.
- **Autorização:**
  - Holder, emissor, Nova e Ember são contas de contrato Ed25519 com credenciais AddressV2 assinadas (`set_auths`).
  - O Executor é autorizado por mecanismos reais de host (invoker direto e `authorize_as_current_contract`).
  - **Não há `mock_auths` nem `mock_all_auths`.**
  - O setup do token (mint, allowance, compliance, identidade) é semeado com `as_contract`, como na TASK-001.
- **Causa das rejeições:** o cliente `try_` reduz erros de host a `Error(Context, InvalidAction)`. A causa é lida do primeiro evento de diagnóstico de erro da invocação, atribuindo códigos de contrato pelo contrato emissor e falhas de auth pelo endereço no evento `"Unauthorized function call for address"`.
- **Estado após rejeição:** toda rejeição exige snapshot integral idêntico ao anterior (saldos, allowance, `State` 1 e 2, contextos).

## 2. Fluxo e árvore de autorização registrados (SP-1)

Sequência `fn_call` emitida pelo host para `Executor.execute(1, holder, payee, 50)` em A9-H:

```
-> executor.execute
  -> gate.stage                      (auth do Executor: invoker direto)
  -> token.transfer_from             (auth do Executor como spender: invoker direto)
    -> identity.verify_identity  x2
    -> gate.transferred              (token.require_auth: invoker direto)
      -> nova.__check_auth           (assinatura Ed25519 do agente)
  -> gate.ctx                        (pós-condição: contexto consumido)
```

Autorizações efetivamente usadas:

| Endereço | Mecanismo | Invocação autorizada | Fonte da evidência |
|---|---|---|---|
| nova | Conta (`__check_auth`) | `gate.transferred(move, token, executor, 1, 0, holder, payee, 50)` | `Env::auths()` do host |
| executor | Invoker (`authorize_as_current_contract`) | `gate.transferred(exec, 1, holder, payee, 50, nonce)` | Construída pelo Executor (não aparece em `Env::auths()`) |
| executor | Invoker direto | `gate.stage`, `token.transfer_from` | Regra de invoker |
| token | Invoker direto | `gate.transferred` (chamador) | Regra de invoker |

- `Env::auths()` lista **apenas** Nova (`auths.len() == 1`). O host não expõe trackers de invoker à observação de testes.
- A prova de que a atestação do Executor é exigida e consumida é **diferencial** (SP-2, SP-3, SP-4, SP-5) e estrutural: não há `__check_auth` para o Executor na sequência de chamadas.
- **Associação contexto↔operação.** `nonce` do `stage` = `nonce` atestado = `State(1).last_nonce` (6775509081846337106, determinístico no testutils).

## 3. Resultados SP-1 a SP-6

As causas foram observadas no host. "Ok" significa que a transferência foi efetivada.

| ID | Caso | A9-H | A3+A9 |
|---|---|---|---|
| SP-1 | Fluxo honesto `stage → attest → transfer_from` (Nova, id 1) | **Ok** | Ok |
| SP-1 | Controle: Ember, id 2 | Ok | Ok |
| SP-2 | Controle: atestação idêntica | Ok | Ok |
| SP-2 | Atestação com `id=2` | **Auth(executor)** | Ok |
| SP-2 | Atestação com `amount=49` | **Auth(executor)** | Ok |
| SP-2 | Atestação com `nonce+1` | **Auth(executor)** | Ok |
| SP-2 | Atestação com `to=other` | **Auth(executor)** | Ok |
| SP-3a | Atestação **antes** do `stage` | **Auth(executor)** | Ok |
| SP-3b | `stage`, atestação, sub-chamada intermediária (view), transfer | **Auth(executor)** | Ok |
| SP-3c | Controle: ordem correta | Ok | Ok |
| SP-4a | Resíduo de T1. Em T2, **mesmo ledger**: transfer sem `stage` e sem atestar | **Auth(executor)** | **Ok (consome o resíduo)** |
| SP-4b | T2: atesta `(id 2, 50)` com nonce novo, sem `stage` | **Auth(executor)** | Ok |
| SP-4c | T2: Executor **malicioso** lê o resíduo e o atesta | Ok (esperado, ver §6) | Ok |
| SP-4d | Controle: `execute` honesto com assinatura **anterior** de Ember | Ok, consome o contexto novo | Ok |
| SP-4e | Ledger L+1: transfer sem `stage` | `Gate::StaleContext` | `Gate::StaleContext` |
| SP-4f | Resíduo do id 2 não bloqueia o id 1 no mesmo par | Ok | Ok |
| SP-4g | Falha engolida (`try_transfer_from`) confirma o resíduo e depois tenta consumi-lo sem `stage` | **Auth(executor)** | **Ok** |
| SP-4g | Controle: outro mandato no mesmo par | Ok | Ok |
| SP-5 | 1 `stage`, 1 atestação, 2 transfers | `Gate::NoContext` | `Gate::NoContext` |
| SP-5 | Re-`stage` sem re-atestar | **Auth(executor)** | Ok |
| SP-5 | Re-atestar sem re-`stage` | `Gate::NoContext` | `Gate::NoContext` |
| SP-5 | Controle: re-`stage` e re-atestar | Ok (`seq`=2) | Ok |

**SP-6 — recursos de `execute` honesto (testutils, contratos nativos).**

| Cenário | Modo | Instruções | Memória (B) | `write_entries` | `write_bytes` |
|---|---|---:|---:|---:|---:|
| 2 mandatos | A9-H | 1 029 313 | 116 657 | 6 | 872 |
| 2 mandatos | A3+A9 | 1 025 170 | 116 369 | 6 | 872 |
| 52 mandatos | A9-H | 1 517 700 | 388 657 | 6 | 872 |
| 52 mandatos | A3+A9 | 1 513 557 | 388 369 | 6 | 872 |
| 2 mandatos + 100 entradas não relacionadas | A9-H | 1 337 704 | 252 657 | 6 | 872 |
| 2 mandatos + 100 entradas não relacionadas | A3+A9 | 1 333 561 | 252 369 | 6 | 872 |

- **Delta da atestação:** +4 143 instruções (+0,40%) e +288 B, **constantes** nos três cenários.
- **Escritas independentes do número de mandatos.** Em A0 eram 1,7 KB → 15,5 KB entre 2 e 52 mandatos (probe da Fase 1). Aqui, 872 B fixos.
- O crescimento de instruções também ocorre com entradas que a transação não toca. É um artefato do tamanho do ledger de teste, não do desenho (§15.10 do adendo).

## 4. Os seis objetivos do spike

| # | Objetivo | Resultado |
|---|---|---|
| 1 | `authorize_as_current_contract` no fluxo real Executor → Token → Gate | **Confirmado** (SP-1). O hook do Gate, duas chamadas abaixo, aceita a atestação. Não houve reentrada. |
| 2 | Versões fixadas | **Confirmado** (lock idêntico ao da raiz, `--locked`) |
| 3 | Autorização independente do agente no callback | **Preservada.** Tupla idêntica à da TASK-001, `nova.__check_auth` dentro de `gate.transferred`. Falhas do agente aparecem como `Auth(nova)` (C-SEQ, C-ROLL). |
| 4 | SP-1 a SP-6 | Todos executados e conforme o esperado |
| 5 | Duração da atestação × validade do contexto, separadamente | **Separadas** pela matriz 2×2 do SP-5: sem contexto dá `NoContext` independentemente da atestação; com contexto e sem atestação do frame dá `Auth(executor)`. SP-3a/b mostram que a atestação vale **só para a próxima sub-chamada**. SP-4e e C-TTL mostram a validade do contexto por ledger e por TTL. |
| 6 | Associação inequívoca contexto↔operação | **Confirmada.** A atestação amarra `(id, from, to, amount, nonce)`, e qualquer campo divergente é rejeitado (SP-2). O nonce do `stage` aparece em `State.last_nonce` (SP-1). Um contexto novo não é confundido com um residual (SP-4d: `last_nonce ≠ nonce residual`). |

## 5. Condições do parecer

Todas foram incorporadas na **§15 do adendo**, com evidência:

| Condição | Seção | Testes |
|---|---|---|
| Ledger × invocação | §15.1 | SP-4e × SP-3/SP-5 |
| Isolamento persistente, de autorização e recuperabilidade | §15.2 | — |
| Saldo e allowance compartilhados | §15.3 | C-SHARE, `Contract(#101)` |
| Grant ou State ausente | §15.4 | `UnknownMandate`, `NoState` |
| TTL, arquivamento e restauração | §15.5 | C-TTL |
| Revogação, consumo e sequência | §15.6 | — |
| Rollback com resíduo | §15.7 | C-ROLL |
| Autorização anterior × intenção anterior | §15.8 | — |
| Valores positivos e aritmética verificada | §15.9 | C-POS |
| Qualificação das medições | §15.10 | — |
| Pares incompatíveis | §15.11 | C-PAIR, C-AMT |
| Matriz atualizada | §15.12 | — |

## 6. Limitações

1. **Contratos nativos, sem Wasm.** Os custos valem só de forma relativa. O testutils não modela leitura de disco, tamanho de transação nem VM.
2. **"Mesmo ledger"** é modelado como invocações raiz consecutivas no mesmo `Env`, sem avançar a sequência. Não exercita ordenação real de transações, execução paralela nem mempool.
3. **PRNG.** O PRNG do testutils é determinístico (o mesmo nonce aparece em fixtures diferentes). Na rede, a semente é por transação, segundo a documentação do Soroban (não verificado aqui). A unicidade do nonce dentro de um `Env` foi verificada (SP-4d).
4. **Trackers de invoker não são observáveis** via `Env::auths()`. A evidência da atestação é diferencial.
5. **Atribuição de causa** depende do formato textual dos eventos de diagnóstico do env-host 28.0.2. É um helper de teste, não lógica de contrato.
6. **Arquivamento.** O testutils (footprint de gravação) devolve o valor persistido após o TTL. A restauração real na rede não foi exercitada.
7. **Superfície do Executor.** Os caminhos `x_*` e a flag `Config.attest` existem **só no spike** e não podem chegar à Fase 2.
8. **Não cobertos:**
   - pause, freeze e identidade como falhas do token;
   - dois holders distintos (I-9);
   - dispatcher OZ com Gate como `ComplianceModule`;
   - Identity com `recovery_target`;
   - os tipos `Standard`, `Forced` e `Recovery`, que o Gate continua rejeitando (R-3 do desenho).

## 7. Premissas de confiança remanescentes

| Premissa | Consequência se falhar |
|---|---|
| Código e `Config` do Gate imutáveis. Token OZ ligado ao Gate | Toda a política fica sem efeito |
| **Executor não malicioso** | Pode forjar a atestação (SP-4c) e censurar tudo. **Não** move fundos sem a assinatura do agente (INV-1, válida em todos os casos) |
| Executor sem upgrade, ou com upgrade restrito ao emissor | Mesmas consequências da linha anterior |
| Custódia das chaves dos agentes e janela de `signature_expiration_ledger` | Uso bearer dentro da janela por qualquer submissor |
| Emissor confiável (já é inerente ao RWA: forced, freeze, pause) | — |
| Semântica do host para escopo de trackers e reentrada (env-host 28.0.2) | Reverificar a cada upgrade de protocolo ou SDK |
| Allowance e saldo compartilhados | Concorrência de recurso entre mandatos (aceita, §15.3) |

## 8. Recomendação arquitetural final

**Adotar A9-H na Fase 2.** O spike confirmou o mecanismo e encontrou custo marginal (+0,4% de instruções, sem escritas extras). Ela é a única variante que:
- fecha a janela do mesmo ledger para um Executor **defeituoso** (SP-4a, SP-4b, SP-4g, SP-5);
- preserva a assinatura independente do agente, a tupla assinada, o spender e a allowance compartilhados e a interface SEP-57.

O fallback A3+A9 não é necessário.

Forma recomendada para a Fase 2:

1. **Executor** com superfície única: `execute`, na ordem `stage → authorize_as_current_contract → transfer_from → pós-condição`. Sem upgrade e sem `try_`.
2. **Gate** sempre com atestação (sem flag), com `Ctx.ledger` mantido como defesa em profundidade e erros tipados.
3. **Storage:** `State` persistent criado no `issue`, com a política de TTL da §15.5.
4. **Mandatos do mesmo par:** continuam separados por assinatura e por frame, não por storage. A separação estrutural fica para A4.

## 9. Critérios para aprovação da Fase 2

1. **Cenários originais.** Os 16 cenários da TASK-001 foram portados para o Executor com a tupla assinada do agente **inalterada** e passam.
2. **Regressão do HIGH-01.** Os testes de regressão (P1/P2 da Fase 1, SP-4a, SP-4b, SP-4g) **falham em `97a9c6a`** (ou na variante A3+A9) e **passam** na Fase 2. Os dois resultados ficam registrados.
3. **Matriz.** A matriz da §15.12 está portada como testes permanentes, só no modo A9-H, incluindo os itens marcados Fase 2 (I-9, A-3 completo, R-3).
4. **Controles e causas.** Toda negativa tem controle positivo equivalente e verifica a causa: erro tipado do Gate, `Executor::NotConsumed`, `Auth(<endereço>)` ou código do token.
5. **Superfície mínima.** Nenhum método `x_*`, flag de modo, função privilegiada de limpeza nem upgrade. A superfície do Executor é `execute`.
6. **Escritas O(1).** `write_entries` e `write_bytes` não variam com o número de mandatos. As medições qualificadas são registradas, e uma medição em Wasm é desejável.
7. **TTL.** Política de TTL implementada e testada. `Grant`/`State` ausentes nunca viram estado padrão.
8. **Documentação.** README e `results.txt` atualizados com riscos e premissas (§6 e §7).
9. **Processo.** Revisão independente. Sem deploy e sem alteração de `main`. Commits só com autorização.

---

SPIKE_READY_FOR_REVIEW
