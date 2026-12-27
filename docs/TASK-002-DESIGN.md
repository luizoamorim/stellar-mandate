# TASK-002 — Atomicidade do Router / HIGH-01 — Desenho (Fase 1)

Estado: **DESIGN_READY_FOR_REVIEW** · Base: `97a9c6a` · Branch: `feat/task-002-router-atomicity`
Nenhuma alteração de contrato, commit, push ou deploy foi feita. Este arquivo é o único artefato novo (não rastreado).

---

## 1. Reprodução

Toolchain: rustc/cargo 1.100.1, soroban-sdk 28.0.0, soroban-env-host 28.0.2 (lock), stellar-tokens 0.8.0.

```
cargo test --locked --lib -- --test-threads=1                         -> 16 passed
cargo test --locked --lib signed:: -- --nocapture --test-threads=1    -> 6 passed
  revoked=false holder=800 allowance=200
  revoked=true  holder=850 allowance=250
```

O resultado é idêntico a `results.txt`.

## 2. Análise da arquitetura atual

Fluxo de uma transferência via mandato:

```
Submitter -> Router.execute(id, from, to, amount)
               ├─ Gate.stage(id)                  [router.require_auth -> invoker]  escreve Pending=id (instance)
               ├─ Shares.transfer_from(router, from, to, amount)
               │     ├─ router.require_auth()     [invoker]
               │     ├─ validate_transfer         (pause, freeze, saldo livre, Identity.verify_identity x2)
               │     ├─ spend_allowance(from, router)
               │     ├─ Base::update
               │     └─ Gate.transferred(snap_from, snap_to, amount, Delegated(router), token)
               │           ├─ token.require_auth()  [invoker]
               │           ├─ lê Pending -> id; checa revogação, expiração, principal, payee, cap
               │           ├─ agent.require_auth_for_args(move, token, router, id, seq, from, to, amount)
               │           └─ remove Pending; Spent+=; Seq+=; Seen=router
               └─ assert!(!Gate.pending())
```

Por que `Pending` existe: o hook do OZ 0.8.0 (`Compliance::transferred` / `ComplianceModule::on_transfer`) tem assinatura fixa `(from, to, amount, kind, token)`, sem memo ou contexto. Com um spender compartilhado (o Router), o hook não consegue saber qual mandato está sendo exercido. Os mandatos 1 (Nova) e 2 (Ember) têm o mesmo `(principal, payee, spender)`. O `id` precisa chegar ao hook por fora da chamada.

Propriedades do código atual:

| Propriedade | Situação em 97a9c6a |
|---|---|
| Integridade (nenhum movimento sem assinatura do agente certo) | **Vale mesmo com Router comprometido.** A assinatura amarra `id`, `seq`, `from`, `to` e `amount`, e o hook roda dentro do token. |
| Atomicidade | Vale **se** o Router propagar o erro. A rollback da transação é feita pelo host. |
| Isolamento entre mandatos | **Não vale.** Existe um slot global único. |
| Recuperação | **Inexistente.** Não há caminho para limpar `Pending`. |
| Escala | Todo o estado (Grant/Spent/Seq/Revoked/Seen/Pending) fica em *instance storage* (um único ledger entry). |

### 2.1 Evidência executada (probe descartável)

O probe é uma cópia do crate num diretório temporário. O repositório não foi tocado. Ele adiciona ao Router três caminhos que modelam um Router defeituoso ou comprometido: `stage_only`, `execute_swallow` (usa `try_transfer_from`) e `move_unstaged`.

| # | Cenário | Resultado observado |
|---|---|---|
| P1 | `stage_only(2)` (Ember) e depois `execute(1)` com autorização válida de Nova | `pending=true` persiste após a invocação, e Nova é **rejeitada**. Uma falha no mandato 2 bloqueia o mandato 1 (DoS global). |
| P2 | `execute_swallow` com hook falhando (assinado 50, roteado 51) | Retorno externo `Ok(false)`, saldo 1000 (frame do token revertido), **`Pending` confirmado no ledger**. |
| P3 | Após `Pending(2)` órfão: `move_unstaged` com assinatura de Nova (id 1) e depois com assinatura de Ember (id 2) | Nova é rejeitada. Ember **consome o slot órfão numa invocação posterior** (950). Há acoplamento entre invocações, mas sem escalada: continua exigindo a assinatura do agente do id preparado. |
| P4 | Terceiro chama `Gate.stage` ou `Gate.transferred` diretamente | Rejeitado (falta auth de invoker do router ou do token). |
| P5 | `TransferKind::Standard` no hook | Rejeitado. O Gate da fixture bloqueia a transferência própria do holder e os caminhos Forced/Recovery. |
| P6 | Custo de `execute` versus número de mandatos (modo nativo) | 2 → 0,57M instr / 1,7 KB escritos. 12 → 0,99M / 4,5 KB. 52 → 2,67M / 15,5 KB. 122 → ~5,6M instr. **Cresce de forma linear.** |
| P7–P9 | ≥132 mandatos | `execute` falha com `Error(Budget, ExceededLimit)` em `soroban-env-host/src/auth.rs:1810`. É o *shadow budget* de observação de auth do testutils, **não** um limite de rede. Mostra o crescimento do instance entry, mas não serve como limite on-chain. |

## 3. Modelo de confiança

| Ator | Poder | Confiado para |
|---|---|---|
| Holder (principal) | Coassina `issue`, revoga sozinho, concede allowance ao Router | — |
| Issuer | Coassina `issue`, controla Identity (veto por elegibilidade) | Política de elegibilidade |
| Agente | Assina `Gate.transferred` com argumentos customizados | Somente o próprio mandato |
| Router | Detém a allowance compartilhada; único que pode chamar `stage`; único spender aceito | **Liveness** (executar ou não). Integridade: **nada**. Isolamento: **hoje, sim** (é o HIGH-01). |
| Token (OZ RWA) | Chama o hook após `update`, com snapshots pré-operação | Código fixo da biblioteca 0.8.0 |
| Gate | Política de mandato | Código fixo, config imutável |
| Submitter | Qualquer um pode submeter entradas assinadas até `signature_expiration_ledger` | Nada |
| Host Soroban | Ver §4 | Semântica do protocolo |

Limites das declarações: elas tratam da invocação autorizada. Não identificam quem submeteu a transação, qual modelo de IA foi usado nem identidade legal (como já diz o README).

## 4. Garantias: Soroban versus implementação do Router

### 4.1 Fornecidas pelo host (verificadas no fonte do env-host 28.0.2)

- **G1 Atomicidade da transação.** Uma invocação raiz que falha descarta todas as escritas e eventos.
- **G2 Rollback de sub-chamada.** Um frame que falha restaura o storage map, os eventos e o snapshot do auth manager (`host/frame.rs` `pop_context`, ~l.253–270). O nonce de uma assinatura usada num frame revertido também volta: a entrada assinada continua reutilizável, o que já se vê em `amount_and_replay`.
- **G3 `try_call` só recupera erros recuperáveis** (`host.rs` ~l.2515–2575, `host/error.rs::is_recoverable`). Estouro de budget e de footprint aborta a transação inteira. Erros de contrato e de auth **podem ser engolidos** pelo chamador. É a raiz de P2.
- **G4 Re-entrada proibida** em chamadas externas (`frame.rs` ~l.1150–1179, "Contract re-entry is not allowed"). Consequências:
  (a) o Gate não pode ser reentrado durante o hook;
  (b) **o Gate não pode ser o spender** (Gate → token → Gate.transferred é re-entrada);
  (c) o hook não pode ler o estado do Router (o Router está na pilha);
  (d) o OZ usa isso para justificar os snapshots.
- **G5 Auth de invoker.** O contrato chamador direto satisfaz `require_auth` automaticamente. Daí `token.require_auth()` no hook e `router.require_auth()` em `stage` amarrarem o chamador.
- **G6 Entradas de auth** têm nonce e `signature_expiration_ledger`, e podem ter raiz numa invocação não raiz (`Gate.transferred`).
- **G7 Não existe storage transitório** (escopo de transação) nem hash da transação no `Env`. Qualquer estado entre chamadas é estado de ledger. Temporary storage tem TTL mínimo configurado pela rede (16 ledgers no default do testutils).

### 4.2 Dependentes do Router (código atual)

- **R1** Chamar `stage` antes de `transfer_from`. Se não chamar, o hook falha: é fail-safe.
- **R2** Propagar a falha (sem `try_`). Se não propagar, ocorre P2.
- **R3** Não fazer stage sem transferir. Se fizer, ocorre P1.
- **R4** Não expor outros caminhos de spender, nem upgrade.

Quando R2 ou R3 são violados hoje, o resultado é **DoS global e acoplamento entre invocações**, nunca movimento não autorizado.

## 5. Alternativas avaliadas

| | Alternativa | Integridade c/ Router comprometido | Isolamento | Recuperação | Preserva hipótese (spender/allowance compartilhados) | Compat. OZ 0.8.0 / SDK 28 | Custo / complexidade |
|---|---|---|---|---|---|---|---|
| A0 | Status quo (slot global, `assert!(!has)`) | ✅ | ❌ global | ❌ | ✅ | ✅ | O(N mandatos) por execução |
| A1 | A0 + `clear_pending()` do issuer | ✅ | ❌ até haver intervenção | manual | ✅ | ✅ | Adiciona caminho privilegiado. **Rejeitada.** |
| A2 | Overwrite no `stage` + match exato no hook (chave global) | ✅ | liveness ✅, contenção ❌ (todas as txs disputam 1 chave) | automática | ✅ | ✅ | baixo |
| **A3** | **Intent com escopo, autocurativo, ligado ao ledger, em temporary storage, + estado por mandato em persistent** | ✅ | ✅ entre (principal,payee) distintos. Mandatos com o mesmo (principal,payee) ficam separados semanticamente (ver §9 R-1) | automática (overwrite, ligação ao ledger, TTL) | ✅ | ✅ (assinatura do hook inalterada) | O(1). Aproximadamente 60–100 linhas de contrato |
| A4 | Spender por mandato (sub-router determinístico com salt=id). O hook mapeia `Delegated(spender)` → id, **sem estado pendente** | ✅ | ✅ estrutural | não se aplica | ❌ (allowance por mandato, holder aprova N spenders) | ✅ | Deploy e approve por mandato. Muda o experimento da TASK-001 |
| A5 | Agente como spender (allowance direta ao agente) | ✅ se o hook exigir args customizados | ✅ | não se aplica | ❌ (contradiz `alternate_spender_with_allowance`) | ✅ | Árvore de auth mais complexa |
| A6 | Mover `require_auth` do agente para `stage` | ✅ (via match exato) | igual a A3 | igual a A3 | ✅ | ✅ | Muda a raiz assinada e quebra o vínculo com o hook real. **Rejeitada.** |
| A7 | Gate = Router (fundir) | — | — | — | — | **Inviável**: re-entrada (G4b) | — |
| A8 | Hook lê o contexto do Router | — | — | — | — | **Inviável**: re-entrada (G4c) | — |

## 6. Arquitetura recomendada: A3 "Scoped Self-Healing Intent"

### 6.1 Layout de storage

| Tipo | Chave | Valor | Escrita |
|---|---|---|---|
| instance | `Config` | `{issuer, token, router}` | só no construtor |
| persistent | `Grant(id)` | `Mandate` (imutável) | `issue` |
| persistent | `State(id)` | `{spent, seq, revoked, seen}` | `execute` (hook), `revoke` |
| temporary | `Intent(from, to)` | `{id, amount, ledger}` | `stage` (overwrite), removida no hook |

A chave do intent é **derivável só dos argumentos do hook**. Por isso o escopo é `(from, to)` e não `id`.

### 6.2 Semântica

```
Gate.stage(id, from, to, amount):
    cfg.router.require_auth()
    temp.set(Intent(from,to), {id, amount, ledger: now})      // SEMPRE sobrescreve; nunca assert de vazio

Gate.transferred(from, to, amount, kind, token):
    token == cfg.token; token.require_auth()
    Delegated(s) com s == cfg.router, senão erro (comportamento de fixture mantido; ver R-3)
    it = temp.get(Intent(from.address, to.address))           // ausente -> NoIntent
    it.amount == amount && it.ledger == now                    // senão IntentMismatch / StaleIntent
    temp.remove(Intent(..))
    m = Grant(it.id); st = State(it.id)
    !st.revoked, now <= m.expires, principal/payee, spent+amount <= cap   // erros tipados
    m.agent.require_auth_for_args((move, token, router, id, seq, from, to, amount))   // PAYLOAD INALTERADO
    State(id) = {spent+amount, seq+1, revoked, seen: router}

Router.execute(id, from, to, amount):
    gate.stage(id, from, to, amount)
    token.transfer_from(router, from, to, amount)              // sem try_: propaga
    assert!(!gate.has_intent(from, to))                        // pós-condição (defesa em profundidade)
```

### 6.3 Por que resolve o HIGH-01

- **Isolamento.** Nenhuma operação sobre o mandato X escreve chaves de Y. Um intent órfão nunca bloqueia ninguém, porque o `stage` sobrescreve (P1 vira passa).
- **Recuperação sem privilégio.** Um intent órfão (a) é inutilizável no ledger seguinte por causa da ligação ao ledger, (b) é sobrescrito pelo próximo `stage` no mesmo escopo e (c) expira por TTL. A correção não depende do TTL.
- **Atomicidade.** Com o Router honesto, G1 e G2 garantem tudo ou nada sobre {saldo, allowance, State(id), Intent}. Com Router desonesto, o pior caso é uma invocação sem efeito. Não há efeito em outros mandatos nem movimento sem assinatura.
- **Autorização do agente preservada.** A tupla assinada é byte a byte a mesma. As 6 provas assinadas continuam válidas como regressão.
- **Orçamento.** A execução lê Config (instance, pequeno), Grant(id) e State(id), e escreve State(id) e Intent. O custo passa a ser O(1) no número de mandatos. Txs de holders ou payees diferentes deixam de disputar o mesmo ledger entry do Gate.

### 6.4 Invariantes formais (alvo dos testes)

- **INV-1 Autorização.** Toda redução de saldo do principal com `spender = router` implica auth válida do `agent` de `id` sobre a tupla exata, mandato não revogado nem expirado, e `spent' ≤ cap`. Vale para qualquer comportamento do Router.
- **INV-2 Atomicidade.** Com o Router honesto, `execute` confirma todas as 6 componentes de estado ou nenhuma, e não deixa Intent.
- **INV-3 Isolamento.** Para `X ≠ Y`, nenhuma invocação envolvendo só X altera `Grant(Y)` ou `State(Y)` nem impede uma execução válida de Y.
- **INV-4 Não escalada.** Comprometer o Router dá no máximo perda de liveness dos mandatos que passam por ele.
- **INV-5 Ledger-binding.** Um intent criado no ledger L não é consumível em L' > L.

## 7. Matriz de testes

Convenções: **[A0✗]** marca os testes que devem **falhar em 97a9c6a** e passar em A3 (prova de regressão do HIGH-01). Routers adversariais são variantes test-only registradas como `cfg.router` de um Gate próprio. Testes com prefixo `S` usam a fixture assinada.

| ID | Propriedade | Cenário | Esperado |
|---|---|---|---|
| A-1 | Atomicidade | Sucesso | Os 7 componentes de `state()` atualizados, Intent ausente, `seen=router` |
| A-2 | Atomicidade | Cada rejeição do Gate (revogado, expirado, payee fora de escopo, cap, agente errado, valor, seq) | Rollback total, Intent ausente, erro tipado |
| A-3 | Atomicidade | Falhas do token (allowance insuficiente, saldo, freeze, pause, identidade) | Rollback total, incluindo o Intent |
| A-4 | Atomicidade | Router falha **após** a transferência (pós-condição violada) | Transferência revertida |
| A-5 | Atomicidade | Entrada assinada usada numa tentativa revertida | Reutilizável depois (nonce revertido, G2). Documenta a propriedade |
| I-1 [A0✗] | Isolamento | `stage_only(2)` e depois `execute(1)` válido | Nova executa |
| I-2 [A0✗] | Isolamento | `execute_swallow` falhando e depois execuções válidas de 1 e 2 | Ambas executam, estado anterior intacto |
| I-3 [A0✗] | Isolamento | Intent órfão no ledger L, `move_unstaged` em L+1 com a assinatura correta do id preparado | `StaleIntent` |
| I-4 | Isolamento | Intent órfão no mesmo ledger | Só a assinatura do agente do id preparado com valor exato passa (limite documentado) |
| I-5 | Isolamento | `stage(X)`, `stage(Y)`, transferência | Só a assinatura de Y é aceita |
| I-6 | Isolamento | `stage(id, 50)` e transferência de 51 com assinatura de 51 | `IntentMismatch` |
| I-7 | Isolamento | Duas `transfer_from` após um único `stage` | A segunda dá `NoIntent` |
| I-8 | Isolamento | Revogar ou exaurir o cap de 2 | `Grant(1)` e `State(1)` inalterados (comparação explícita) |
| I-9 | Isolamento | Dois holders distintos, intent órfão de um | O outro não é afetado; chaves distintas |
| R-1 | Recuperação | Intent órfão e depois `execute` honesto no mesmo escopo | Sobrescreve e executa |
| R-2 | Recuperação | Avançar além do TTL mínimo temporário | `has_intent=false` |
| R-3 | Recuperação | Superfície da API | Nenhuma função privilegiada de limpeza |
| Z-1 | Autorização | Terceiro chama `stage` ou `transferred` | Rejeitado (P4) |
| Z-2 | Autorização | Os 16 testes existentes | Passam sem alterar a construção do payload assinado |
| S-1 [A0✗] | Autorização assinada | Assinaturas reais: Ember com intent órfão, Nova executa | 950, Ember intacto |
| S-2 | Autorização assinada | Assinaturas reais: entrada pré-assinada de Ember após `stage_only` em ledger posterior | Rejeitada |
| B-1 | Orçamento | `execute` com N=2 e N=100 mandatos | `write_bytes` igual; instruções dentro de ±5% |
| B-2 | Orçamento | Tabela A0 × A3 (instr, mem, entries, bytes) | Registrada em `results.txt` |
| B-3 | Orçamento | TTL persistente de Grant/State estendido no `issue`/`execute` até cobrir `expires` | Entrada viva até a expiração do mandato |

## 8. Critérios de aceite (Fase 2)

1. `cargo test --locked --lib` passa com os 16 testes originais mais a matriz §7. O payload assinado do agente não muda.
2. Os testes [A0✗] são executados contra `97a9c6a` e **falham**, e passam na nova versão. Os dois resultados ficam registrados.
3. As negativas originadas no Gate verificam um **código de erro tipado** (`#[contracterror] GateError`). As de auth verificam a classe de erro do host.
4. Nenhuma escrita do Gate durante `execute` fora de `State(id)` e `Intent(from,to)`. `Config` imutável.
5. B-1 satisfeito: custo O(1) no número de mandatos.
6. Nenhuma função privilegiada nova. Issuance (holder+issuer) e revogação (só holder) inalteradas.
7. README e `results.txt` atualizados com números medidos e riscos residuais. Simulador `web/` inalterado.
8. Sem deploy, sem alteração de `main`, commits só com autorização.

## 9. Riscos residuais

- **R-1** Mandatos com o mesmo `(principal, payee, router)` (caso Nova/Ember) compartilham o escopo do Intent. A separação é **semântica** (assinatura amarra `id`, intent por invocação, ligado ao ledger), não estrutural. Só A4 dá separação estrutural.
- **R-2** O Router (ou qualquer submitter) escolhe *quando* usar uma entrada assinada dentro da janela de `signature_expiration_ledger`. Isso é inerente ao auth do Soroban. Mitigam: expiração curta, `seq` e revogação.
- **R-3** O Gate da fixture rejeita Standard, Forced, Recovery e outros spenders. Isso é incompatível com a semântica do OZ (módulos de política devem isentar tipos privilegiados) e bloqueia a transferência própria do holder. Em produção o Gate deve ser um `ComplianceModule` atrás do dispatcher OZ: `on_transfer`, com auth do dispatcher vinculado em vez de `token.require_auth()`. Fora do escopo da TASK-002.
- **R-4** A allowance `(owner, router)` é compartilhada: um mandato pode esgotá-la e deixar outro sem saldo. Isolamento de recurso exige `allowance ≥ Σ caps restantes` ou A4.
- **R-5** Os custos medidos são de contratos nativos. Não incluem VM Wasm. O crate é `#![cfg(test)]` e não gera Wasm. Os números valem apenas de forma relativa.
- **R-6** Persistent entries arquivadas tornam o mandato inutilizável até serem restauradas. É fail-safe (perde liveness, não integridade).
- **R-7** Router único e imutável por Gate. Trocar o Router exige um novo Gate.
- **R-8** O TTL e a eviction de temporary dependem da configuração da rede. A ligação ao ledger torna a correção independente disso.
- **R-9** Não há validação em Testnet, de árvores de invocação exatas nem de inicialização real (pendências do README mantidas).

## 10. Plano de implementação proposto (aguarda autorização)

1. Testes [A0✗] e routers adversariais test-only. Rodar contra `97a9c6a` para registrar o vermelho.
2. `GateError` tipado.
3. Migração de storage (§6.1) e semântica de `stage`/`transferred` (§6.2), com o Router ajustado.
4. Restante da matriz, incluindo B-1/B-2, e atualização de README e `results.txt`.
5. Entrega para revisão independente (revisor independente).

Probe de evidência (fora do repo, descartável): `<scratch>/probe/src/probe.rs`
