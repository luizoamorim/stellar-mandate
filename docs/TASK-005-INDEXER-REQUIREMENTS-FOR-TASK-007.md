# Indexador de eventos: limites do laboratório e requisitos para a TASK-007

Origem: achado F-03 do parecer final da TASK-005 R1 (revisor independente, 25/12/2026). Este documento **não implementa** infraestrutura de rede. Ele registra o que o indexador de laboratório da árvore de contratos prova e o que não prova, e encaminha os requisitos operacionais à TASK-007, a quem pertencem a persistência e o consumo de eventos em rede.

## 1. O que é o indexador desta árvore

`integration-tests/src/harness.rs` (`Indexer`, `source_page`, `EventKey`, `Cursor`, `reconcile_history`) é um **instrumento de teste**. Ele valida, sobre o fluxo de eventos confirmados do host local, a semântica que um consumidor precisa respeitar:
- vinculação a uma rede e ao endereço exato do Gate;
- esquema estrito `v = 1`;
- deduplicação por evento (rede, contrato, hash de transação, índice original);
- ordem por cursor;
- retomada em memória;
- conciliação com `grant(id)` e `state(id)`.

Os testes que o exercitam são EV-06, EV-07, EV-10, SCH-01 a SCH-03 e S5.

## 2. Limites conhecidos (não corrigidos nesta árvore, por desenho)

| Limite | Onde | Consequência |
|---|---|---|
| `ingest` avança o checkpoint para o maior cursor do lote **antes** de filtrar rede, validar o esquema e testar conflito | `Indexer::ingest` | Um erro no meio de um lote deixa estado parcial: linhas e checkpoint já avançados. Não há transação atômica. |
| A paginação supõe a fonte ordenada no domínio do cursor `(ledger, ordem da transação, índice)` | `source_page`, `Indexer::sync` | Fontes de redes diferentes não têm um cursor comum. Em EV-10 a segunda rede é só concatenada ao fim e ignorada pelo filtro. Não há processamento integral de cursores independentes por rede. |
| A retomada é **em memória** (clone do estado) | EV-10 | Não há gravação durável nem reinício de processo. |
| As rejeições de esquema não são deduplicadas | `Indexer::rejected` | Reentregar um evento rejeitado o registra de novo. |
| O hash de transação é de laboratório: SHA-256 de rede, ledger e ordem local | `Demo::record_stream` | Não é o hash real da transação nem a numeração real de eventos da rede. |
| Não há tratamento de reorganização, retenção, janelas de RPC nem limites de consulta | — | Fora do escopo local. |

Nenhum desses limites afeta a lógica financeira dos quatro Wasm. Eles dizem respeito só ao consumo dos eventos.

## 3. Requisitos operacionais encaminhados à TASK-007

1. **Fonte e checkpoint por rede**, com o endereço exato do Gate esperado (do manifesto confirmado) e o tipo `Contract`. Ignorar outros contratos e redes.
2. **Posição original preservada:** ledger, hash real da transação, ordem da transação no ledger e índice do evento na meta da transação. A chave de deduplicação é (rede, contrato, hash da transação, índice do evento).
3. **Esquema:** aceitar só `v = 1`, com os tópicos, chaves e tipos exatos (`docs/TASK-005-CONTRACT-INTERFACES.md` §2). Rejeitar e registrar o resto, de forma idempotente.
4. **Persistência consistente:** linhas aceitas, rejeições e cursor gravados na **mesma** transação de armazenamento. O checkpoint só avança depois que o lote foi gravado por completo.
5. **Testes obrigatórios na infraestrutura:**
   - interrupção no meio de uma página;
   - retomada após conflito (mesma chave, conteúdo diferente);
   - reentrega de páginas e de eventos já rejeitados;
   - reinício de processo com estado durável;
   - transação com vários eventos do Gate dividida entre páginas;
   - mais de uma rede e mais de um Gate.
6. **Conciliação periódica** com `grant(id)` e `state(id)`, pelas regras de `reconcile_history`: um issued primeiro com `expires` do Grant, `seq_after` contínuo até `State.seq`, soma igual a `spent`, revogação única, terminal e coerente com `State.revoked`.
7. **Eventos de chamadas falhas** (diagnóstico) nunca entram no histórico financeiro, inclusive quando a raiz termina com sucesso (SP-8b).

Não copie o `Indexer` de teste como consumidor real.
