# TASK-002 — Fase 1B — Adendo de reavaliação arquitetural (A9)

Estado: **ARCHITECTURE_ADDENDUM_READY_FOR_REVIEW** · Base: `97a9c6a` · Branch: `feat/task-002-router-atomicity`

> **Errata (Fase 2).** N-01: a garantia de origem do contexto estava superestimada. N-02: o "+0,40 %" mede só a verificação; a atestação completa custa +2,37 %. N-08: `run-spike.sh` mascara falhas. Ver `docs/TASK-002-PHASE2-REPORT.md` §12. O restante deste documento está inalterado.

> **Revisão 1C (nomenclatura e condições).**
> - O Executor controlado pelo emissor, chamado "A5" no pedido original, passa a se chamar **A9**, alinhado ao parecer do revisor independente. As variantes viram **A9-H** (com atestação) e **A3+A9**.
> - "A5" no `TASK-002-DESIGN.md` continua significando "agente como spender".
> - Os riscos `R-A1` a `R-A5` mantêm o prefixo `R-A`.
> - As condições do parecer `DESIGN_APPROVED_WITH_CONDITIONS` estão incorporadas na §15.
> - A evidência experimental está em `docs/TASK-002-SPIKE-REPORT.md`.
Complementa `docs/TASK-002-DESIGN.md`, que segue inalterado e em revisão pelo revisor independente. Nenhum contrato ou teste foi alterado. Não houve commit, push nem deploy.

Fontes verificadas nesta fase:

| Fonte | Ponto verificado |
|---|---|
| soroban-env-host 28.0.2 `src/auth.rs` | `maybe_check_invoker_contract_auth` ~l.1164–1220 e `pop_frame` ~l.1667–1720 |
| soroban-env-host 28.0.2 `src/host/frame.rs` | Re-entrada (~l.1150–1179) e rollback (~l.253–270) |
| soroban-env-host 28.0.2 `src/host.rs` | `try_call` ~l.2515–2575 |
| soroban-sdk 28.0.0 `env.rs` | `authorize_as_current_contract` (exemplo A→B→C) |
| stellar-tokens 0.8.0 `rwa/storage.rs` | `transfer_from` ~l.916–940. É o único gasto de allowance do RWA |
| SEP-57 v0.4.0 (Draft, 2026-09-08) | Seções "Compliance Hook Design" e "Architecture Overview" |

---

## 0. Conclusão curta

1. **A9 não é uma arquitetura nova.** É a formalização do Router da TASK-001 com outro modelo de confiança.
   - O Router atual já tem código fixo e é o único spender.
   - Ele já faz `stage → transfer_from → assert!(!pending)` numa única invocação, sem `try_`, sem método só de staging e sem upgrade.
   - O que A9 acrescenta: o emissor passa a responder pelo código do Executor, e o intermediário externo não confiável passa a ser um papel explícito à frente dele.
   - Não há diferença de mecanismo. Com um Executor defeituoso, A9 sozinha tem exatamente os modos de falha de A0 (slot global travado, P1/P2).
2. **O pedido original está certo no diagnóstico.** Temporary storage com validação do mesmo ledger **não** é uma fronteira transacional.
   - Transações do mesmo ledger são aplicadas em ordem serializável, e T2 enxerga o que T1 gravou.
   - A3 sozinha deixa a janela do mesmo ledger como limite documentado (I-4 do desenho original).
3. **A fronteira transacional real é o frame da invocação do Executor.** Ela pode ser **verificada pelo protocolo**, e não só assumida, assim:
   - o Executor emite `authorize_as_current_contract` para a chamada exata `Gate.transferred(...)`;
   - o Gate exige `executor.require_auth_for_args(...)` no hook;
   - o host só mantém essa autorização durante a próxima sub-chamada do Executor (`auth.rs` `pop_frame`).
   - Um contexto residual de outra transação, ou de outra sub-chamada, deixa de ser consumível.
4. **Recomendação: A3+A9 com atestação de frame (chamada de "A9-H").** Antes da implementação, um spike de 1–2 testes deve confirmar a semântica da atestação. Se o spike falhar, o fallback é A3+A9 sem atestação, que ainda domina cada alternativa isolada. A4 fica registrada como evolução pós-hackathon.

## 1. A9 versus o Router atual

| Requisito A9 | Router em 97a9c6a | Delta |
|---|---|---|
| Intermediário externo encaminha | `execute` já é chamável por qualquer um (o papel existe, mas não tem nome) | Nomear o papel |
| Executor controlado ou aprovado pelo emissor | Router fixo, registrado no `Config` do Gate (construído pelo emissor no teste) | Premissa de governança |
| Executor como spender compartilhado | Allowance `(owner, router)` = 400 | Nenhum |
| Gate independente | Sim | Nenhum |
| Token OZ RWA | Sim | Nenhum |
| Autorização independente do agente | Sim, no hook | Nenhum |
| Contexto preparado e consumido no fluxo atômico | `stage`, depois o hook remove | Nenhum |
| Falha obrigatória se o callback não consumir | `assert!(!check.pending())` | Nenhum |
| Nenhuma operação do intermediário confirma staging isolado | Router não expõe staging. `Gate.stage` exige auth do router | Nenhum |

Conclusão: o delta de código de A9 é praticamente zero. O HIGH-01 dizia que "um router capaz de fazer stage e sair, ou de engolir erros, não foi validado". A9 responde a isso por **premissa** (Executor auditado e controlado pelo emissor), não por **mecanismo**.

## 2. Reentrada com Executor e Gate separados

Pilha de chamadas de A9-H:

```
Executor.execute                                  pilha: [E]
 ├─ Gate.stage            (retorna)               pilha: [E, G] -> [E]
 ├─ authorize_as_current_contract([Gate.transferred(ctx...)])   (função do host, não é sub-chamada)
 ├─ Token.transfer_from                           pilha: [E, T]
 │    ├─ Identity.verify_identity x2              pilha: [E, T, I]
 │    └─ Gate.transferred                         pilha: [E, T, G]   G não está na pilha: OK
 │         ├─ token.require_auth()                invoker direto = T
 │         ├─ executor.require_auth_for_args(..)  tracker de invoker criado por E (sem chamar E)
 │         └─ agent.require_auth_for_args(..)     entrada assinada (conta: __check_auth de LocalAccount)
 └─ Gate.has_ctx (view)                           pilha: [E, G]      OK
```

Regras que mantêm o desenho compatível com a proibição de reentrada (G4):

- **O Gate nunca chama o Executor nem o Token.** Os dois estão na pilha durante o hook. `require_auth` sobre o endereço do Executor não invoca o contrato: é resolvido pelo tracker de invoker. Se a atestação faltar, o host tenta o caminho de conta. O Executor não tem `__check_auth`, então isso falha fechado.
- **Ordem obrigatória no Executor: `stage` antes de `authorize_as_current_contract`.** O tracker só vale para a *próxima* sub-chamada. Se a autorização vier antes do `stage`, ela é consumida pela chamada ao Gate e sai de escopo.
- Atrás do dispatcher OZ, a pilha do hook vira `[E, T, Compliance, Gate]`. Isso continua compatível: `Gate.stage` é chamado diretamente pelo Executor, e a atestação vale para chamadas mais profundas (exemplo A→B→C da documentação do SDK).
- Não é possível fundir Gate e Executor: `G → T → G` é reentrada (A7 do desenho original).

## 3. Allowance e autorização de cada invocação

| Invocação | Quem autoriza | Mecanismo |
|---|---|---|
| `Token.approve(holder, Executor, cap_total, exp)` | Holder | Assinatura do holder |
| `Gate.issue(id, m)` | Holder **e** Emissor | Duas entradas assinadas |
| `Gate.revoke(id)` | Holder | Assinatura |
| `Executor.execute(...)` | Ninguém (o intermediário apenas submete e paga a taxa) | — |
| `Gate.stage(...)` | Executor | Auth de invoker direto (G5) |
| `Token.transfer_from(Executor, ...)` | Executor | Auth de invoker direto |
| `Gate.transferred(...)`: chamador | Token | `token.require_auth()` (ou o dispatcher vinculado, atrás do OZ) |
| `Gate.transferred(...)`: frescor do contexto | Executor | `authorize_as_current_contract`, com escopo de frame |
| `Gate.transferred(...)`: a operação | Agente do mandato | Entrada assinada com raiz em `Gate.transferred` e tupla customizada |

**A allowance vai para o Executor**, uma por holder e compartilhada entre os mandatos. O intermediário não recebe allowance.

## 4. O intermediário precisa ser o spender?

**Não.** A proposta de valor consiste em:
- uma única delegação do holder;
- vários agentes com mandatos independentes, escopados e revogáveis individualmente;
- tudo aplicado pelo hook SEP-57 do emissor.

Ela depende de existir **um spender compartilhado**, não de **quem** ele é. Tirar o papel de spender do intermediário é *melhor* para a proposta:
- comprometer o intermediário passa a não render nada além de escolher o momento de submeter entradas que já possui;
- o holder não precisa confiar a allowance a cada app ou gateway.

Custo: integradores deixam de ser spenders permissionless e passam a chamar o Executor. Para um token RWA, cujo emissor já detém `forced_transfer`, `freeze` e `pause`, esse custo de confiança é marginal.

## 5. Intermediário não confiável, Executor confiável e Executor comprometido

| Capacidade | Intermediário não confiável | Executor confiável | Executor defeituoso (bug, não malicioso) | Executor malicioso |
|---|---|---|---|---|
| Mover fundos sem a assinatura do agente | ❌ | ❌ | ❌ | ❌ (INV-1: o hook exige a assinatura do agente) |
| Escolher o momento ou a ordem de entradas assinadas válidas | ✅ (bearer dentro de `signature_expiration_ledger`) | — | — | ✅ |
| Censurar | Só o próprio tráfego | ❌ | parcial | ✅ (é o único spender, então pode censurar tudo) |
| Deixar contexto residual | ❌ (sem acesso a `stage`) | ❌ (pós-asserção e G1) | **A0/A9: ✅, trava global (P1/P2). A3: ✅, sobrescrevível. A9-H: ✅, mas inconsumível** | ✅ |
| Consumir contexto residual | ❌ | ❌ | A0/A3: no mesmo ledger, com a assinatura do agente certo. **A9-H: ❌ (falta a atestação)** | ✅ (forja a atestação, mas já poderia fazer `stage`: sem escalada) |
| Afetar outros mandatos | ❌ | ❌ | A0/A9: ✅ (DoS). A3/A9-H: ❌ | ✅ (via censura, que é inerente ao spender único) |

Ponto central: a trava global do HIGH-01 **não acrescenta nada a um Executor malicioso**, que já pode censurar tudo. Ela pesa no caso **defeituoso**, e esse é o caso que importa para um protótipo e para auditoria. A9-H converte "Executor sem bug de staging" de premissa em verificação do host.

## 6. Reaproveitamento de contexto residual no mesmo ledger

- **Fato.** Estado de temporary storage gravado por T1 no ledger L é visível para T2 no mesmo L. A ligação ao ledger de A3 fecha o caso L+1, mas não o caso L.
- **Quem poderia consumir.** Só uma `transfer_from` com `spender = Executor`, que exige a auth do Executor (só o código do Executor) **e** a assinatura do agente do `id` residual sobre a tupla exata (`seq` atual, `amount`).
- **A3.** Consumir é possível apenas por um caminho defeituoso do Executor que transfira sem fazer `stage`. Não há escalada, mas também não há fronteira.
- **A9 (= Router atual).** No caminho honesto, o resíduo é impossível: se o callback não consumir, a pós-asserção dá panic e o G1 reverte o `stage`. Com bug, o comportamento é o de A0.
- **A9-H.** O hook exige `executor.require_auth_for_args((exec, id, from, to, amount))`. O tracker criado em T1 **não existe** em T2, e também não existe em outra sub-chamada da mesma invocação. Em T2, um Executor honesto só atesta o que acabou de preparar com `stage`, que já sobrescreveu o resíduo. **O resíduo fica inconsumível por regra do host.**

## 7. Nonce, sequência, expiração, versão, revogação e vínculo à operação

| Mecanismo | Camada | Garante | Lacuna e recomendação |
|---|---|---|---|
| Nonce da entrada de auth | Host | Cada entrada assinada é usável uma vez. Se a tentativa reverter, o nonce volta (G2) | — |
| `signature_expiration_ledger` | Host | Limita a janela "bearer" | **Não é visível ao contrato.** Opcional v2: `deadline` na tupla assinada, checado pelo Gate. Isso muda o payload, então fica fora da TASK-002 |
| `seq` por mandato | Gate | Ordem e unicidade por mandato. Uma entrada pré-assinada para `seq=n` morre quando `n` é consumido | — |
| Expiração do mandato (`expires`) | Gate | Fim do mandato independe da allowance (teste existente) | — |
| Versão do mandato | Gate | Hoje é desnecessária: `Grant` é imutável e `issue` rejeita `id` existente, então não há ABA | Se surgir alteração de cap ou payee, incluir `epoch` no `State` e na tupla assinada |
| Revogação | Gate | Só o holder revoga, de forma terminal, com efeito na próxima transação. A ordem no mesmo ledger segue a ordem das transações | Não há revogação pelo emissor (fora do escopo, já documentado) |
| Vínculo à operação | Host e Gate | O host liga a assinatura a rede, contrato (Gate) e função (`transferred`). A tupla liga `move`, token, Executor, `id`, `seq`, `from`, `to` e `amount`. Trocar o Executor invalida as assinaturas pendentes | — |
| Atestação do Executor (A9-H) | Host | Frescor do contexto com escopo do frame | Não é assinatura. Custa só a verificação do tracker |
| Persistent arquivado | Host | Acessar `Grant` ou `State` arquivado falha, então o `id` não pode ser reemitido enquanto estiver arquivado | Comportamento fail-safe |

## 8. Caminhos de falha

| Caminho | A0 / A9 | A3 | A9-H |
|---|---|---|---|
| `stage` por quem não é Executor | Rejeitado | Rejeitado | Rejeitado |
| `transfer_from` falha em pause, freeze, identidade, saldo ou allowance | Rollback total (G1) | idem | idem |
| Hook rejeita | Rollback total | idem | idem |
| **Callback ausente** (Gate não registrado como compliance ou módulo; dispatcher trocado pelo admin) | Pós-asserção falha e reverte: falha fechada | idem, se houver pós-asserção | idem |
| Callback chamado duas vezes num único `stage` | A segunda: `unwrap` em `None` | `NoIntent` | `NoIntent` (e a atestação já foi consumida) |
| `stage` duas vezes | A segunda falha (assert de vazio) | Sobrescreve | Sobrescreve; a atestação define qual vale |
| Erro engolido via `try_` (Executor defeituoso) | Resíduo global (P2) | Resíduo com escopo, sobrescrevível | Resíduo inconsumível |
| `stage` sem transferência (Executor defeituoso) | Trava global (P1) | Sem trava | Sem trava |
| Repetir a mesma entrada assinada | Nonce consumido: rejeitado | idem | idem |
| Assinatura nova com `seq` velho | Rejeitado | idem | idem |
| Armazenamento residual | Instance, sem expiração | Temporary, expira por TTL | Temporary. No caminho honesto, criado e removido na mesma transação |
| Erro não recuperável (budget, footprint) | Aborta a transação inteira (G3) | idem | idem |

## 9. Compatibilidade com o SEP-57 sem mudar a interface

- O SEP-57 v0.4.0 fixa `transferred(from: AccountSnapshot, to: AccountSnapshot, amount, kind: TransferKind, token)`, sem parâmetro de contexto, e adota "one hook per operation" justamente por causa da atomicidade do Soroban. O OZ 0.8.0 implementa o mesmo.
- **A3, A9 e A9-H não alteram nenhuma assinatura do SEP-57.** O contexto entra por storage do próprio Gate. A atestação entra pela auth do host. Os dois canais ficam fora da interface.
- **A4** também é compatível, porque usa `TransferKind::Delegated(spender)` como discriminador.
- Ressalvas para produção (já em R-3 do desenho original):
  - o Gate deve ser um `ComplianceModule::on_transfer` atrás do dispatcher, autenticando o dispatcher vinculado;
  - deve isentar `Forced` e `Recovery` e não bloquear `Standard`;
  - o Identity Verifier do SEP-57 também exige `recovery_target`, que a fixture não expõe.

## 10. Garantias do protocolo versus premissas de confiança

| Garantia | Fonte | Premissa |
|---|---|---|
| Nenhum movimento sem a assinatura do agente certo sobre a tupla exata | Host (auth) + código do Gate + código do OZ | Código do Gate e do token corretos e imutáveis |
| Tudo ou nada por transação | Host (G1/G2) | — |
| O chamador do hook é o token | Host (invoker) | Token configurado com o Gate |
| `stage` só pelo Executor | Host (invoker) | Executor correto em `Config` |
| Frescor do contexto (A9-H) | Host (escopo do tracker) | Executor não malicioso |
| Contexto consumido ou transação revertida | Código do Executor (pós-asserção) | **Executor confiável** |
| Isolamento entre mandatos sob Executor defeituoso | A3 (escopo e sobrescrita) + A9-H (atestação) | — |
| Liveness | — | Executor e intermediário não censuram |
| Poderes do emissor sobre o token (forced, freeze, pause) | OZ RWA | Emissor confiável (premissa já inerente ao RWA) |

## 11. Custos, complexidade e viabilidade

Os números são estimativas qualitativas: a medição real (B-1/B-2) entra na Fase 2.

| | Custo por execução | Storage | Mudança de código | Fixtures assinadas | Risco técnico | Estimativa |
|---|---|---|---|---|---|---|
| A3 | O(1), 1 entrada temporary + `State(id)` | Migração para persistent | Gate e Router pequenos | Payload inalterado | Baixo | ~1 dia |
| A4 | O(1), sem contexto | Persistent + 1 instância de contrato por mandato | Factory, Gate e fixtures | **Re-assinar tudo** (o spender muda por mandato) | Médio | 2–3 dias |
| A9 | Igual a A0: O(N) (instance) | Nenhuma | Quase nada (renomear e documentar) | Inalterado | Baixo, mas **não resolve o HIGH-01 por mecanismo** | ~0,5 dia |
| A3+A9 | Igual a A3 | Igual a A3 | Igual a A3 + pós-asserção formal | Inalterado | Baixo | ~1 dia |
| **A9-H** | A3 + 1 chamada de host e 1 verificação de tracker, sem criptografia | Igual a A3 | A3+A9 + atestação (~15 linhas) | Inalterado | **Médio-baixo: depende do spike** | ~1,5 dia |

## 12. Matriz de decisão

Escala 0–3. Peso entre parênteses.

| Critério | A3 | A4 | A9 | A3+A9 | **A9-H** |
|---|---|---|---|---|---|
| Integridade com Executor comprometido (3) | 3 | 3 | 3 | 3 | 3 |
| Isolamento com Executor defeituoso (3) | 2 | 3 | 0 | 2 | 3 |
| Fronteira transacional verificada pelo protocolo (3) | 1 | 3 | 1 | 1 | 3* |
| Preserva o spender e a allowance compartilhados, hipótese da TASK-001 (2) | 3 | 0 | 3 | 3 | 3 |
| Payload do agente inalterado (2) | 3 | 1 | 3 | 3 | 3 |
| SEP-57 sem alteração (2) | 3 | 3 | 3 | 3 | 3 |
| Custo e escala (1) | 3 | 2 | 1 | 3 | 3 |
| Viabilidade no hackathon (2) | 3 | 1 | 3 | 3 | 2 |
| **Total ponderado (máx. 54)** | **45** | **39** | **37** | **45** | **52** |

\* Condicionado ao spike da §13. Sem ele, A9-H se reduz a A3+A9 (45). A3 e A3+A9 empatam na pontuação, mas A3+A9 formaliza a pós-asserção e o papel do intermediário.

**Recomendação independente: A9-H (A3 + A9 + atestação com escopo de frame), com A3+A9 como fallback.**

Ela incorpora a contribuição do pedido original: a fronteira passa a ser a invocação do Executor, não o storage nem o ledger. Também mantém o que A9 sozinha não entrega: isolamento mecânico contra um Executor defeituoso. Hipótese, payload assinado e interface SEP-57 ficam preservados.

## 13. Spike obrigatório antes da Fase 2 (aguarda autorização)

> **Fase 1C:** executado. SP-1 a SP-6 confirmaram o esperado nos dois modos. Resultados em `docs/TASK-002-SPIKE-REPORT.md`. O fallback A3+A9 não foi necessário.

| ID | Teste | Resultado esperado |
|---|---|---|
| SP-1 | Executor → Token → Gate. O Gate exige `executor.require_auth_for_args(t)` e o Executor emitiu `authorize_as_current_contract([Gate.transferred(t)])` depois do `stage` | Aceito |
| SP-2 | Igual ao SP-1, mas com a tupla atestada diferente da exigida (`id` ou `amount`) | Rejeitado |
| SP-3 | Atestação emitida *antes* do `stage` | Rejeitada (o tracker sai de escopo). Confirma a regra de ordem |
| SP-4 | Contexto residual de T1 e, em T2 (mesmo ledger), um caminho do Executor que transfere sem `stage` e sem atestar | Rejeitado |
| SP-5 | Duas `transfer_from` na mesma invocação com uma única atestação | A segunda é rejeitada |
| SP-6 | Medição de custo (instruções e memória) com e sem atestação | Delta registrado |

Critério do spike: SP-1 a SP-5 passam. Se SP-1 ou SP-3 divergirem do esperado, adotar o fallback A3+A9 e registrar a divergência.

Acréscimos à matriz de testes do desenho original (§7):
- **SP-1 a SP-5** como testes permanentes.
- **F-1:** callback ausente (token com compliance que não é o Gate) faz o `execute` reverter.
- **F-2:** Executor defeituoso com `try_` não deixa resíduo consumível (substitui I-4 do desenho original).

## 14. Riscos residuais (delta sobre o §9 do desenho original)

- **R-A1 Censura.** Um Executor malicioso censura todos os mandatos. É inerente ao spender único. Só A4 ou vários Executors aprovados reduzem isso.
- **R-A2 Semântica da atestação não verificada empiricamente.** As afirmações vêm do fonte do host e da documentação do SDK. O spike da §13 é condição para a Fase 2.
- **R-A3 Governança do Executor.** "Controlado pelo emissor" pressupõe Executor imutável, ou upgrade restrito ao emissor. Upgrade do Executor não dá movimento sem o agente, mas dá censura.
- **R-A4 Sem prazo visível ao contrato.** A janela bearer depende de `signature_expiration_ledger` escolhido pelo assinante. Mitigação v2: `deadline` na tupla.
- **R-A5 Allowance compartilhada.** Continua o R-4 do desenho original: um mandato pode esgotar a allowance e deixar os outros sem saldo.


## 15. Condições do parecer independente (revisor independente) — incorporadas na Revisão 1C

Cada condição remete à evidência em `spikes/task-002-a9h/results.txt` (IDs de linha `ROW`, `EVID` e `COST`).

### 15.1 Validade de ledger versus escopo de invocação

São verificações **independentes**, com causas de rejeição distintas.

| Verificação | Natureza | Onde vive | Rejeição | Evidência |
|---|---|---|---|---|
| `Ctx.ledger == ledger atual` | Validade de **dado** (o contexto não sobrevive a outro ledger) | Storage temporário do Gate | `Gate::StaleContext` | SP-4e |
| Atestação do Executor | **Escopo de invocação** (vale só para a próxima sub-chamada do frame do Executor) | Tracker de invoker do host | `Auth(executor)` | SP-2, SP-3a/b, SP-4a/b/g, SP-5 (re-stage sem re-atestar) |

- A validade de ledger **não** é uma fronteira transacional: SP-4a, SP-4b e SP-4g são aceitos em A3+A9 dentro do mesmo ledger.
- O escopo de invocação é a fronteira. A validade de ledger permanece como defesa em profundidade.

### 15.2 Três tipos de isolamento

| Tipo | Definição | Garantido por | Limite | Evidência |
|---|---|---|---|---|
| **Persistente** | Nenhuma operação sobre X escreve `Grant(Y)` ou `State(Y)` | Chaves por `id` | `Ctx(from,to)` é **compartilhado** por mandatos do mesmo par (é transitório) | SP-1 (`st2` intacto), C-REV |
| **De autorização** | A operação sobre X exige a assinatura do agente de X para `(id, seq, from, to, amount)` e a atestação do frame atual | Host (auth de conta e de invoker) | Executor malicioso forja a atestação (SP-4c) | SP-2, C-SEQ, SP-4 |
| **Recuperabilidade** | Um resíduo nunca bloqueia e nunca exige ação privilegiada | Sobrescrita no `stage`, `StaleContext`, TTL temporário | — | SP-4f, SP-4g (controle), C-ROLL (controle), C-TTL |

### 15.3 Saldo e allowance compartilhados

- Não há isolamento de recurso entre mandatos do mesmo holder. A allowance `(holder, Executor)` e o saldo são comuns.
- Exemplo: o id 2, com cap livre, é rejeitado pelo token (`Contract(#101)` = `InsufficientAllowance` do OZ) depois que o id 1 consome a allowance (C-SHARE).
- Isso é declarado como **não objetivo** do desenho. O holder dimensiona `allowance ≥ Σ caps restantes` se quiser evitar a concorrência. Só A4 elimina o problema.

### 15.4 Ausência de Grant ou State

- `issue` cria `Grant(id)` e `State(id)` na mesma invocação. Ninguém mais cria `State`.
- `Grant` ausente gera `Gate::UnknownMandate`. `State` ausente com `Grant` presente gera `Gate::NoState`.
- **Nunca** se usa um estado padrão: isso reabriria `seq=0` (replay) e `spent=0` (cap). Evidência: C-GRANT, C-STATE e o controle do id 2.

### 15.5 Política de TTL, arquivamento e restauração

| Entrada | Storage | Política | Evidência |
|---|---|---|---|
| `Config` | instance | Imutável. TTL da instância mantido operacionalmente pelo emissor | Spike estende as instâncias no setup |
| `Grant(id)`, `State(id)` | **persistent** | No `issue`: `extend_ttl` até `expires − now + TTL_MARGIN` (limitado a `max_ttl`). **Proibido** usar temporary para `State`: a expiração zeraria `seq` e `spent` | C-TTL: TTL 20 090 para `expires` 20 000 |
| `Ctx(from,to)` | temporary | TTL mínimo da rede. A correção **não depende** do TTL (atestação + ledger) | C-TTL: TTL 15, depois `None` |

- **Arquivamento.** Uma entrada persistent arquivada **não é ausente**: precisa ser restaurada e volta com o valor persistido.
- **Observado no testutils** (modo de footprint de gravação): após o TTL, a leitura devolveu `State{spent:50, seq:1}`, o valor real, não o padrão (C-TTL).
- **Não verificado no spike:** a semântica de restauração na rede (restauração explícita ou automática, com custo de aluguel). Fica como critério para Testnet.

### 15.6 Revogação, consumo e sequência

- Revogado gera `Gate::Revoked`, com o controle do outro mandato ativo.
- Replay da entrada consumida gera `Auth(nova)`.
- Assinatura nova com `seq` velho gera `Auth(nova)`. O controle com `seq` 1 passa.
- A tupla assinada é idêntica à da TASK-001 (C-REV, C-SEQ).

### 15.7 Correção das expectativas de rollback com resíduo pré-existente

- A expectativa A-2 do desenho original ("Intent ausente" após uma falha) está **errada** quando já havia resíduo.
- O correto é: **estado idêntico ao anterior à chamada, incluindo o resíduo**. C-ROLL mostra que o resíduo do id 2 com o mesmo nonce permanece após a falha do id 1.
- O helper `with()` do spike aplica essa regra a **todas** as rejeições (comparação integral do snapshot).

### 15.8 Autorização anterior ainda válida versus intenção anterior inválida

| | Exemplo | Resultado A9-H |
|---|---|---|
| Autorização anterior válida | Entrada de Ember assinada **antes** do resíduo, não consumida, não expirada, `seq` atual | **Aceita** com contexto novo (SP-4d). `State.last_nonce` ≠ nonce residual |
| Intenção anterior inválida | Contexto residual de T1 consumido em T2 sem `stage` e sem atestação do frame | **Rejeitada** (SP-4a, SP-4b, SP-4g) |

A assinatura do agente é um bearer válido até `signature_expiration_ledger` e `seq`. O contexto vale apenas dentro do frame que o preparou.

### 15.9 Valores positivos e aritmética verificada

- `amount ≤ 0` gera `Gate::InvalidAmount`, rejeitado já no `stage`.
- `spent + amount > cap` gera `Gate::CapExceeded`.
- Estouro de i128 (`spent`) e de u32 (`seq`) gera `Gate::Overflow` (`checked_add`).
- No `issue`, `cap ≤ 0` ou `expires < now` gera `InvalidMandate`.
- Evidência: C-POS.

### 15.10 Qualificação das medições (SP-6)

- **Contratos nativos.** Sem VM Wasm, sem leitura de código e sem tamanho de transação. Os valores servem só para **comparação relativa** sob condições idênticas.
- **Instruções crescem com o tamanho do ledger de teste**, inclusive com entradas que a transação não toca: 100 entradas não relacionadas em outro contrato levam de 1,03M para 1,34M instruções. Isso é um artefato do testutils, compatível com o host clonar o mapa de storage em memória a cada frame.
- **Métricas robustas:** `write_entries` (6) e `write_bytes` (872) **constantes** com 2 ou 52 mandatos e com 100 entradas não relacionadas.
- `disk_read_entries=0` reflete o modelo de leitura do testutils, não a rede.
- **Delta A9-H − A3+A9:** +4 143 instruções (+0,40%) e +288 bytes de memória, constantes nos três cenários. Entradas e bytes escritos são iguais.

### 15.11 Pares incompatíveis

- **`stage` com par ≠ `Grant`:** `Gate::PairMismatch` (falha rápida antes de gravar contexto).
- **Transferência para um par diferente do preparado:** o hook não encontra contexto para o par real e retorna `Gate::NoContext`. O contexto do par preparado é revertido junto com a transação (C-PAIR).
- **Valor movido diferente do preparado:** `Gate::ContextMismatch` (C-AMT).
- **Defesa em profundidade:** o hook recheca `principal/payee` contra o `Grant`.

### 15.12 Matriz de testes atualizada

Mapeamento da matriz §7 do desenho original para a evidência do spike. Os itens marcados **Fase 2** ainda não estão cobertos.

| ID original | Situação | Evidência / observação |
|---|---|---|
| A-1 | ✅ | SP-1 |
| A-2 | ✅ **expectativa corrigida** (§15.7) | C-ROLL e todas as rejeições via `with()` |
| A-3 | parcial | C-SHARE (allowance). **Fase 2:** pause, freeze, identidade, saldo |
| A-4 | ✅ (callback ausente) | C-MISS: `Executor::NotConsumed` |
| A-5 | ✅ implícito | SP-4d (entrada pré-assinada usada depois de falhas) |
| I-1 | ✅ | SP-4f |
| I-2 | ✅ | SP-4g |
| I-3 | ✅ | SP-4e |
| I-4 | **substituído** | A9-H rejeita resíduo no mesmo ledger: SP-4a, SP-4b, SP-4g. SP-4c (malicioso) aceito e documentado |
| I-5 | ✅ | SP-5 (re-stage) |
| I-6 | ✅ | C-AMT |
| I-7 | ✅ | SP-5 (1 stage, 2 transfers) |
| I-8 | ✅ | SP-1, C-REV |
| I-9 | **Fase 2** | Dois holders distintos |
| R-1 | ✅ | SP-4d, SP-4f, C-ROLL |
| R-2 | ✅ | C-TTL |
| R-3 | **Fase 2** | Superfície do Executor reduzida a `execute` (sem `x_*`, sem flag `attest`) |
| Z-1 | ✅ | C-DIRECT |
| Z-2 | ✅ (sem regressão) | Suíte raiz 16/16. **Fase 2:** portar para o Executor |
| S-1 / S-2 | ✅ | Todo o spike usa assinaturas reais |
| B-1 | ✅ (métricas robustas) | SP-6 |
| B-2 | ✅ (A9-H × A3+A9) | SP-6. A0 não é comparável (fixture diferente) |
| B-3 | ✅ | C-TTL |
| **Novos** | ✅ | SP-1 a SP-6, C-GRANT, C-STATE, C-POS, C-PAIR, C-AMT, C-SHARE, C-MISS, C-DIRECT |

---

ARCHITECTURE_ADDENDUM_READY_FOR_REVIEW
