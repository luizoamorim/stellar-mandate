# TASK-007 · Especificação dos cenários de demonstração (revisão R1)

Fonte de verdade: `infra/testnet/scenarios.v1.json` (schema `mandate.testnet.scenarios/v1`). O arquivo é verificado contra o modelo de referência `scripts/testnet/mandate_testnet/scenarios.py` por `mt7 scenarios check` e pelos testes em `tests/testnet/test_scenarios_feed.py`. Esses testes incluem os vetores recalculados de forma independente pelo Codex B.

O modelo **não é o contrato**. Ele codifica a semântica pretendida da A9-H para que as expectativas sejam internamente consistentes e possam ser comparadas, passo a passo, com as observações em Testnet.

## Parâmetros e fixture

- Saldo inicial do Holder: **1000 RWA**. Allowance compartilhada (Holder → Executor): **400**.
- Mandatos: **M-01** (Nova) e **M-02** (Ember), ambos com limite acumulado **200** e destinatário **Atlas Fund**.
- Transferências de **50**.
- Atlas Fund e Vega Fund são elegíveis. Vega está fora do escopo dos mandatos, alinhado ao simulador do navegador.
- Cada cenário parte de um estado inicial novo. Pela recomendação D-05, cada cenário usa um conjunto de instâncias próprio, com `run_id` novo e estado inicial comprovado pela leitura pós-deploy. Só criar mandatos novos não restaura saldo nem allowance, e não haverá *reset* público.
- Regra de construção: toda rejeição esperada viola **exatamente uma** condição. Assim, o resultado não depende da ordem em que o contrato faz as checagens. O verificador recusa cenários ambíguos.
- Rejeição é atômica: saldo, allowance, consumo e sequência ficam inalterados.

## Resultados de referência

| Ramo | Cenário | Saldo final | Allowance final |
| --- | --- | ---: | ---: |
| Controle | B | 800 | 200 |
| Revogado | C | 850 | 250 |

## Vetores finais completos (R1)

`expected_final` agora declara o vetor inteiro: valores em strings decimais, sequências em inteiros, e o saldo de **cada** destinatário. O verificador recusa um vetor incompleto ou com destinatário a mais ou a menos.

| Cenário | Saldo | Atlas Fund | Allowance | Nova (consumo, seq) | Ember (consumo, seq, revogado) |
| --- | ---: | ---: | ---: | --- | --- |
| A | 900 | 100 | 0 | — | — |
| B | 800 | 200 | 200 | 100, 2 | 100, 2, não |
| C | 850 | 150 | 250 | 100, 2 | 50, 1, sim |
| D | 950 | 50 | 350 | 0, 0 | 50, 1, sim |
| E | 750 | 250 | 150 | 200, 4 | 50, 1, sim |
| F | 900 | 100 | 300 | 100, 2 | 0, 0, não |
| G | 750 | 250 | 150 | 200, 4 | 50, 1, não |

Invariantes testadas: saldo + destinatários = 1000 em todos os cenários; em B–G, allowance + total transferido = 400. Isso é resultado do **modelo local**, não de execução Soroban.

## Pré-assinatura (R1, P1-01)

`presign_order` é preparação fora da rede. O resultado esperado é `signed_offchain`, e a evidência própria é `offchain_authorization`, com signatário, mandato, sequência, validade da assinatura e hash do preimage. Esses passos têm `executable=false` no feed e entram em uma cobertura separada. Nunca recebem hash de transação nem selo de ledger. O modelo apenas memoriza os campos e a sequência da ordem; ele não prova validade criptográfica.

## Cenários

Notação: `T(agente)` = transferência de 50 ao Atlas Fund por ordem nova do agente.

### A · Baseline com spender compartilhado (sem Gate) · **somente local**

`profile: "local_only"` (decidido em 24/12/2026): até existir um deployment de baseline isolado (A-07), A só tem evidência local. O construtor e o validador do feed recusam evidência de rede para A.
| # | Operação | Resultado |
| - | --- | --- |
| 1 | T(Nova) | aceita |
| 2 | T(Ember) | aceita |
| 3 | Holder zera a allowance (única forma de parar Ember) | aceita |
| 4 | T(Ember) | rejeitada · `allowance_insufficient` |
| 5 | T(Nova) | rejeitada · `allowance_insufficient` (dano colateral) |

Final: 900 / 0. Requer A-07 (deploy de baseline).

### B · A9-H sem revogação (controle)
1. T(Nova): aceita.
2. T(Ember): aceita.
3. Ember pré-assina a ordem 1 (sequência 1): off-chain.
4. Submissão da ordem pré-assinada: aceita.
5. T(Nova): aceita.

Final: **800 / 200**. M-01 e M-02 terminam com consumo 100 e sequência 2.

### C · A9-H com revogação seletiva
Passos 1–3 iguais a B. Depois:

4. Holder revoga M-02.
5. Submissão da ordem pré-assinada: rejeitada · `mandate_revoked`. Tem `after: [3, 4]`: no feed, `ordering_verified` exige o ledger da revogação menor que o da submissão, e a validade da assinatura maior que o ledger da submissão.
6. T(Nova): aceita.

Final: **850 / 250**.

### D · Ordem pré-assinada e posteriormente revogada
1. T(Ember): aceita.
2. Ember pré-assina 50: off-chain.
3. Holder revoga M-02.
4. Submissão: rejeitada · `mandate_revoked` (`after: [2, 3]`).
5. Re-submissão: rejeitada. É um **novo envelope** de transação que reutiliza a mesma autorização pré-assinada, e não a retransmissão do envelope do passo 4: essa retransmissão só provaria a rejeição de duplicata no transporte. A falha anterior não consumiu sequência nem limite.
6. Ordem nova da Ember: rejeitada.

Final: 950 / 350.

**Evidência-alvo do passo 4:** `transaction_failed`, só se a comprovação terminal for especificamente autorizada (D-02). Até lá, mostra-se apenas a classe observada. A prova exige:

- revogação confirmada em ledger anterior ao da submissão;
- assinatura ainda válida no ledger da submissão;
- mesmo agente, mandato e sequência da ordem pré-assinada (`order_binding_verified`);
- resultado terminal `FAILED` com causa de contrato.

A fonte da transação deve ser distinta do Holder, para que a revogação não invalide o número de sequência da conta.

### E · Continuidade operacional de Nova
1. T(Nova).
2. T(Ember).
3. Revoga M-02.
4–6. T(Nova) três vezes, todas aceitas. Nova atinge o limite de 200.

Final: 750 / 150.

### F · Rejeição por elegibilidade do destinatário
1. T(Nova).
2. O Issuer suspende o Atlas Fund.
3. T(Nova): rejeitada · `recipient_ineligible`.
4. O Issuer restaura o Atlas Fund.
5. T(Nova): aceita, o que isola a causa.

Final: 900 / 300. Requer interface de suspender/restaurar (A-03).

### G · Rejeição por limite acumulado
1–4. T(Nova) quatro vezes, totalizando 200.
5. T(Nova): rejeitada · `cap_exceeded`. A allowance restante (200) cobriria a transferência; só o limite bloqueia.
6. T(Ember): aceita.

Final: 750 / 150.

### H · (proposta, não solicitada)
Destinatário elegível fora do escopo do mandato (Vega Fund) → `recipient_out_of_scope`. Espelha o caso "scope" do simulador.

## Operações abstratas e vínculo com contratos

`agent_transfer`, `presign_order`, `submit_presigned`, `revoke_mandate`, `set_allowance` e `set_eligibility` são operações abstratas. O modelo também produz a **operação esperada** de cada passo (ator, valor, destinatário, mandato, sequência e papel do contrato), e a evidência precisa coincidir com ela:

| Operação | Contrato (papel) |
| --- | --- |
| `agent_transfer`, `submit_presigned` | `executor` (cenário A: `baseline_spender`, pendente A-07) |
| `presign_order` | `mandate_gate` (o agente autoriza `Gate.transferred`) |
| `revoke_mandate` | `mandate_gate` |
| `set_allowance` | `rwa_token` |
| `set_eligibility` | `demo_identity` |

O vínculo com as funções concretas continua pendente (A-03, A-04 e A-06). Isso inclui:

- as tuplas `(move, token, executor, id, seq, from, to, amount)` do agente e `(exec, id, from, to, amount, nonce)` da atestação;
- a concessão com dupla autorização;
- `live_until_ledger` da allowance;
- as leituras de `Grant`, `State` e `ctx` por par.

## Categorias de rejeição

`mandate_revoked`, `recipient_out_of_scope`, `recipient_ineligible`, `cap_exceeded`, `allowance_insufficient`, `balance_insufficient`, `sequence_stale`, `authorization_missing`, `authorization_expired`, `other` e `inconclusive` (novo na R1). Uma categoria específica só é aceita com uma base que a sustente; veja [TASK-007-EVIDENCE.md](TASK-007-EVIDENCE.md) §2. O mapeamento a partir dos erros tipados depende do A-08, e o spike usa `assert!`/`panic!`, sem códigos.
