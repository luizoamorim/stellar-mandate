# TASK-007 · Fase 2 R1 · Integração oficial offline da v2

Data: 25/12/2026. Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`, sem commit.

Esta rodada responde a dois pareceres:

- Codex B, parecer da Fase 2 (interno, não distribuído; `PASS_OFFLINE_WITH_CONDITIONS`);
- Codex A, parecer da TASK-004 R1 e do pacote v2 da TASK-005 (interno, não distribuído; V2_PACKAGE_APPROVAL `PASS`).

Decisão da coordenação: adotar a v2 como candidata oficial para integração local.

Restrições cumpridas:

- execução só offline: sem preflight online, RPC, identidades, chaves, contas, funding, deploy, commit ou push;
- escritas desabilitadas (`network_writes_allowed=false`);
- contratos e frontend intocados; o pacote de origem foi apenas lido;
- arquivos alterados só em `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`.

**Entrada:** 79 arquivos, snapshot `31cb75a9…`, idêntico à captura revisada pelo Codex B.

## 1. Integração da v2 (objetivo 1)

- **Pins conferidos:**
  - SHA-256 do `SHA256SUMS` é `3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c`;
  - Gate v2 é `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` (15 174 B);
  - 17 de 17 entradas do `SHA256SUMS` conferem.
- **Importação reproduzível do formato oficial** (`mandate-interface-package/1`) com `mt7 artifacts import-package`. O pacote é recusado, sem nada ser gravado, se qualquer uma destas condições falhar:
  1. o digest do `SHA256SUMS` é igual ao pin;
  2. cada arquivo listado existe com o seu digest;
  3. o `manifest.json` está coberto e tem o schema certo;
  4. wasm, sha256 e bytes de cada contrato no manifesto coincidem com o `SHA256SUMS`;
  5. a ABI decodificada do **binário** (formato 2) é igual ao `spec/*.json` do pacote;
  6. as descrições textuais de eventos do manifesto são iguais às renderizadas da ABI;
  7. cada salt publicado é o SHA-256 do seu rótulo.
- **Resultado:** o conjunto `infra/testnet/artifacts/task-005/` registra pacote v2, eventos v1, `network_validated=false`, status de origem "local-only; pending independent review", digests do `SHA256SUMS` e do manifesto, e a ordem e os salts publicados.
  - Executor, Token e Identity são byte a byte iguais aos da v1; só o Gate mudou (+3 eventos).
- **`task-004` preservado:** impressão digital dos 9 arquivos `3265e17f…`, igual antes e depois. Continua verificável por `check-set`, no formato de ABI 1.
- **Reprodutibilidade sem a árvore do Claude A:** os 13 arquivos não binários do pacote estão versionados como vetor de teste em `tests/testnet/data/mandate-interfaces-v2/`. Os WASM vêm do próprio conjunto. Um teste reimporta e obtém exatamente o conjunto commitado.
- **Plano** (`deploy-plan.json`, revisão `phase-2-r1-offline`):
  - `artifact_set=task-005`, com hashes esperados vindos do conjunto;
  - **namespace próprio `v2`** para novas instâncias (e `v2-scn-<x>` por cenário). O pacote publica rótulos v1 para as suas instâncias de referência, e as instâncias deste plano nunca colidem com elas;
  - E-01 retirado dos uploads (decidido: v2).
  - O plano tem 68 passos: 30 locais, 23 de leitura e 15 de escrita, sem nenhum comando incompleto.
  - Bloqueios restantes: I-01, I-02, P2-IDENTITIES, P2-ONLINE e R-04.

## 2. Remediação P0 (objetivo 2, parecer Codex B §5)

| P0 | Correção | Regressões |
| --- | --- | --- |
| **Vínculo** tentativa–pedido–rede–hash–resposta | Cada confirmação é um registro canônico `mandate.testnet.confirmation/v1`: run, passo, tentativa, rede, pedido `getTransaction{hash}`, origem do hash (`cli_output`), resposta sanitizada e o digest do registro. Uma resposta terminal **sem `txHash`** é recusada ("binding not demonstrable"), e o controle do revisor `SUCCESS` sem `txHash` agora é recusado. Resposta ou hash já vinculados a outra tentativa são recusados, tanto no pipeline quanto no reconcile e no perfil estrito | `BindingRecords.*` (cada elo), `test_pipeline_refuses_a_terminal_response_already_bound`, `test_reconcile_binds_the_current_attempt_and_refuses_reused_proofs` |
| **Comprovantes estritos** (retomada, manifesto, projeção) | `validate(strict=True)` revalida cada escrita `succeeded`/`failed_onchain` pelo registro inline: `tx_hash` igual ao impresso pela tentativa, ledger igual à inclusão, status, digest do registro e da resposta, unicidade, contrato vindo de um deploy confirmado, namespace, rótulo e salt. Aplicado na retomada, antes de cada escrita, no preflight `confirm.manifest`, no `deploy validate`, na publicação do deployment e na fonte das transações confirmadas para eventos. O controle do revisor (8 escritas `succeeded` sem prova) gera 40 problemas e é recusado na publicação | `test_strict_profile_refuses_unproven_success`, `test_confirmed_transactions_come_from_strict_proofs_only`, `test_deployment_commitments` |
| **Desconhecido e expiração**, sem repetição automática | (a) o hash impresso é persistido **antes** de interpretar a saída; (b) `never_signed` removido; (c) hash informado só pelo operador é recusado; (d) `not_submitted` exige janela de validade gravada **antes** do envio, cobertura histórica (`oldestLedger` ≤ início) e `latestLedger` > fim, e hoje a CLI não fornece essa janela (I-04); (e) depois de `not_submitted`, o reenvio exige `--retry-failed` explícito | `test_interrupted_before_the_hash_was_persisted_stays_unknown` (interrupção depois do envio e antes da persistência: continua desconhecido, sem reenvio), `test_reconcile_not_submitted_needs_a_pre_recorded_window_and_coverage`, `test_never_signed_is_no_longer_a_basis` |

## 3. Remediação P1 (objetivo 3)

- **ABI de eventos completa (formato 2):** tipo, ordem, localização (`topic_list`/`data`), prefixos e `data_format` de cada parâmetro.
  - Um teste prova que o formato 1 ignorava a troca `u32`→`address` e que o formato 2 a detecta.
  - Há uma regressão por dimensão.
  - O formato é registrado por conjunto: `task-004` fica no 1, preservado; `task-005` usa o 2.
- **Bootstrap:** entraram `check_grant_m01` e `check_grant_m02` (principal, agente, destino, cap 200, expires) e `check_bootstrap_coherence`, que exige:
  - `approve` confirmado `SUCCESS`, com `live_until_ledger` igual ao parâmetro do run (o token não expõe getter de validade);
  - allowance válida pelo menos até o fim dos mandatos;
  - saldo igual ao supply (titular único);
  - allowance 400 igual à soma dos caps;
  - principal e destino comuns, agentes distintos e `expires` coerente;
  - estados zerados.

## 4. Eventos do Gate v1 (objetivo 4)

`events.py` é um consumidor próprio; o indexador de laboratório dos testes Rust não é usado (Codex A R1-02). Um evento só é aceito se cumprir tudo isto:

- vem de evento `contract`, emitido em chamada bem-sucedida, pelo **endereço exato do Gate** e na rede do run;
- está numa transação com `SUCCESS` provado pelo perfil estrito, com o mesmo ledger;
- tem tópicos `[Symbol, U32]`, dados num mapa com as chaves e os tipos documentados, e **`v == 1`** (outro valor é recusado);
- sua identidade é (rede, contrato, hash, **id original** do evento).

O comportamento da ingestão:

- é idempotente e tem checkpoint persistente;
- tolera páginas sobrepostas e transação dividida entre páginas;
- uma duplicata com conteúdo diferente é erro;
- eventos do token são ignorados, e um evento de mandato vindo de outro contrato é recusado.

A **reconciliação** com `grant`/`state` exige:

- um único `issued`, com `expires` igual ao do Grant;
- `seq_after` de 1 até `State.seq`, sem lacunas;
- soma dos valores igual a `State.spent`;
- `revoked` se e somente se `State.revoked`, com `seq` correspondente;
- nada depois da revogação e nada antes da emissão.

O formato de entrada (`getEvents` com `xdrFormat=json`) está documentado e fica a confirmar na primeira resposta real (I-03). A projeção pública continua **vazia**.

## 5. Frontend e C-01 (objetivo 5)

- Documentados `projection`, `profile`, digest, `feed_kind` e as regras de exibição (TASK-007-FEED-INTEGRATION §5).
- **Proposta de fechamento de C-01:** `mt7 feed publish --deliver-dir D` grava o arquivo endereçado por digest (imutável) e troca de forma atômica o ponteiro `current.json`. `mt7 feed check-delivery D` faz exatamente o procedimento do consumidor (ponteiro, caminho, digest, tamanho, validação pública).
- `web/` não foi alterado.

## 6. Pendências (objetivo 6)

A tabela completa está em TASK-007-DEPENDENCIES §00.

| Item | Situação |
| --- | --- |
| R-04 | Fechado com condições. Depende da **coordenação**, que precisa autorizar as chaves efêmeras de teste do Codex A |
| E-01 | Decidido (v2) |
| I-01 | Parcial. Depende da **integração dos branches** (workspace e lock) para o rebuild |
| I-02 | Aberto. Depende de **rede** e de A-05: assinatura não-source da dupla autorização e do agente com relayer |
| I-03 | Parcial. Depende de **rede**: codificações da CLI e forma JSON dos eventos |
| I-04 | Novo. Janela de validade antes do envio indisponível pela CLI; uma escrita incerta só se resolve por resposta terminal |
| A-05 | Aberto. Depende da **coordenação** |
| A-07 | Aberto. Depende dos **contratos**; A segue `local_only` |
| C-01 | Proposta pronta. Depende do **Claude C** e da **coordenação** (ativação) |

## 6.1 Bloqueio da TASK-010 relatado pelo Codex C (TASK-009 R3)

Relatório: parecer do Codex C sobre a TASK-009 R3 e a TASK-010 (interno, não distribuído), achados HIGH e MEDIUM.

1. **Reprodução no produtor Python.** Feito em cópia da fixture técnica, completando C com C.2 e C.6 confirmados e mantendo C.3 como autorização prévia:
   - a visão técnica valida (`on_chain`);
   - `public_projection` levanta `TypeError: 'NoneType' object is not subscriptable` em `_summarise` (antiga linha 673);
   - com `C.5.observed.evidence_id` apontando para uma entrada inexistente, `validate_feed` levanta `StopIteration` (equivalente Python do achado MEDIUM).
2. **Causa raiz.** A projeção pública remove de propósito a observação do passo fora da rede (pré-assinatura).
   - Na visão técnica, a regra de cobertura `incomplete` impedia chegar à leitura das classes fora da rede.
   - Na pública, a cobertura considera só os executáveis. Quando todos estão confirmados, o código lia `s["observed"]["evidence_class"]` com `observed = None`.
   - Em paralelo, `_entry_by_id` usava `next()` sem valor padrão.
3. **Correção.**
   - As classes fora da rede são derivadas **só das observações presentes**, e a exigência de cobertura técnica está preservada.
   - `_entry_by_id` devolve `None`, e `_ordering` e `_order_binding` ficam indeterminados (`null`) nesse caso.
   - O validador recusa `observed` sem entrada correspondente e, por construção, nunca lança exceção para um documento válido no schema.
4. **Regressões permanentes** (`test_phase2_r1.CodexCPublicCompleteWithPresign`, 7 testes):
   - a reprodução;
   - C e D completos `on_chain` sem crédito à pré-assinatura;
   - recusa estruturada em produção;
   - referência ausente;
   - evidência ausente nunca vira confirmação (sem a confirmação de C.6, o status é `incomplete`);
   - ordem de chaves irrelevante;
   - varredura de mutações de cada campo de passo, sem nenhuma exceção.
5. **Fixtures sintéticas completas:** `examples/feed.complete.fixture.json` e `examples/feed.public.complete.fixture.json`, geradas do modelo por `fixtures_gen.complete_docs`, com runs `fixture-run-c` e `fixture-run-d` e respostas terminais sintéticas em `examples/responses/`.
6. **Distinção preservada:**
   - a pré-assinatura segue `offchain_authorization`, sem `tx_hash`, sem `submission_status` e ausente da projeção pública;
   - submissão e confirmação terminal continuam classes distintas;
   - os vínculos que dependiam da pré-assinatura ficam `null` no público.
7. **Evidência ausente não vira confirmação:** coberto pelo teste correspondente.
8. **Schema v1:** sem impacto (`observed` já anulável; `schema check` ok).

`web/` não foi alterado, a exibição pública continua desabilitada e o leitor JS precisa da correção equivalente (Claude C, TASK-010).

## 7. Validação

| Verificação | Resultado |
| --- | --- |
| Testes | **297**, todos OK. Os 264 anteriores foram preservados. Quatro testes de reconciliação foram reescritos porque o comportamento antes aceito (`never_signed`, hash informado pelo operador, resposta sem `txHash`) era ele mesmo um P0. Um teste da Fase 2 passou a adulterar a resposta efetivamente citada. As regressões novas estão em `test_phase2_r1.py` (30, incluindo 7 do Codex C) e `test_pipeline.py` (+3 líquidos, de 71 para 74; errata da R2, conforme o Codex B) |
| Cópia limpa isolada (`env -i`, HOME e TMPDIR vazios, repositório git de rascunho, toolchain 1.100.1 no PATH) | Python 3.14.2: 297 OK, **0 skip**; Python 3.9.6: 297 OK, **0 skip**; nenhum diretório privado criado, nenhum `__pycache__` ou `target/` |
| Mutações (cópia temporária, uma proteção desligada por vez) | R1: 10/10 detectadas; Fase 2: 13/13 (uma entrada obsoleta substituída pela mutação mais estrita "hash do operador aceito" da Fase 2 R1); Fase 2 R1: 19/19 (17 novas de P0/P1/eventos/entrega + 2 do Codex C) |
| `check-set` | `task-004` e `task-005` ok |
| `schema check`, `scenarios check`, `deploy plan` | ok (plano `ddcbcb71…`, `network_writes_allowed=False`) |
| Feed público | vazio, `public_confirmed`, 7 cenários e 0 evidências; validação pública ok |
| Fixture pública completa | recusada em produção (código 9); aceita com `--allow-fixtures` |
| Escopo | nenhuma alteração fora de `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`; `$HOME/.config/stellar-mandate` inexistente |

O snapshot final está no relatório do chat, porque muda a cada edição.
