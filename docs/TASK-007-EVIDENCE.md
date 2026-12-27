# TASK-007 · Evidências (`mandate.testnet.evidence/v1`, estabilizado na R1)

- Schema estrutural: `infra/testnet/schema/evidence.v1.schema.json`. É gerado por `scripts/testnet/mandate_testnet/schemas.py` e aplicado integralmente pelo validador.
- Regras entre campos: `evidence.py::validate_evidence`.
- Correspondência com o cenário: `evidence.py::correspondence_problems`.
- Validação: `mt7 evidence validate arquivo.json [--allow-fixtures] [--error-map mapa.json]`.
- Exemplos **sintéticos** de todas as classes: `infra/testnet/examples/evidence.*.fixture.json`, gerados por `tests/testnet/fixtures_gen.py`.

**Política de versão.** Até a R1 não havia nenhum consumidor nem evidência real, então as mudanças desta revisão (novas classes, novos campos, resultado `signed_offchain`) foram feitas ainda dentro do v1. A partir da R1, o v1 está congelado: aceita só campos opcionais novos. Qualquer mudança incompatível, como uma nova classe ou um novo resultado, gera v2.

## 1. Campos

| Campo | Conteúdo |
| --- | --- |
| `evidence_id`, `generated_at` | identificador e carimbo UTC. Fixture **sempre** começa com `FIXTURE-`; evidência real **nunca** |
| `fixture` | booleano obrigatório |
| `provenance` | `producer`, `method` (ex.: `rpc:getTransaction`, `rpc:simulateTransaction`, `rpc:sendTransaction`, `agent-signer:auth-entry`, `browser-simulator`), `git_commit` (40 hex; real ≠ só zeros), `git_dirty` (real de rede exige `false`), `run_id` (obrigatório em rede), `toolchain` |
| `network` | `name` (`local` ou `testnet`), `passphrase_sha256`, `protocol_version` e `rpc_host` (obrigatórios em rede) |
| `deployment.contracts` | por papel (`demo_identity`, `mandate_gate`, `executor`, `rwa_token`, `baseline_spender`): `contract_id` e `wasm_hash` |
| `scenario` | `id`, `step`, `attempt` (≥ 1, padrão 1) |
| `operation` | `kind`, `actor`, `contract_role`, `function`, `amount`, `recipient`, `mandate_id`, `sequence`, `order` |
| `transaction` | **só nas classes de transação**: `hash`, `ledger` de inclusão, `confirmation` {`method: rpc:getTransaction`, `status: SUCCESS/FAILED`, `ledger`, `response_sha256` da resposta terminal sanitizada} |
| `simulation` | `latest_ledger` da simulação, custo e erro |
| `submission` | `status`, `rpc_status`, `tx_hash` devolvido pelo `sendTransaction`, `attempted_at` |
| `offchain_order` | ordem preparada fora da rede: `signer`, `mandate_id`, `sequence`, `signature_expiration_ledger`, `payload_sha256` (hash do preimage assinado; nunca a chave) |
| `outcome` | `result` (`accepted`, `rejected`, `signed_offchain`, `unknown`) e `rejection` {`category`, `layer`, `basis`, `contract_error` {`contract_role`, `code`}, `message`} |
| `state` | `observed_via`, `before`, `after`: `holder_balance`, `allowance`, `recipients{papel: valor}`, `mandate{id, consumed, cap, sequence, revoked}` |
| `links` | `{kind, url, subject}` na forma canônica `https://stellar.expert/explorer/testnet/<tx\|contract\|account>/<id>`; `subject` igual ao id da URL |
| `sanitization` | `{applied: true, version, redactions}` |

Valores monetários são **strings decimais**; sequências são inteiros. O schema recusa campos desconhecidos (`additionalProperties: false`).

## 2. Classes (mutuamente exclusivas)

| Fato comprovado | Classe | `result` | Pode ter | Não pode ter |
| --- | --- | --- | --- | --- |
| Simulação local (teste de host, modelo, simulador) | `local_simulation` | accepted / rejected / signed_offchain | `state` (host_test, reference_model, browser_simulator) | rede `testnet`, `transaction`, `submission`, links |
| Simulação RPC | `network_simulation` | accepted / rejected | `simulation.latest_ledger` (obrigatório) | `transaction`, `submission`, link de tx |
| Ordem assinada fora da rede (pré-assinatura) | `offchain_authorization` | signed_offchain | `offchain_order` completo | `transaction`, `submission`, link de tx, `state.after` |
| Envio recusado antes da inclusão | `submission_rejected` | rejected | `submission` {`rejected_before_inclusion`, `ERROR` ou `TRY_AGAIN_LATER`} | `transaction`, link de tx; camada só `transaction` ou `transport` |
| Envio reconhecido sem confirmação | `pending_or_unknown` | unknown | `submission` {`submitted_unconfirmed`, `PENDING` ou `DUPLICATE`, `tx_hash` obrigatório} | `transaction`, ledger, link de tx, `state.after` |
| Envio incerto (timeout, sem resposta) | `pending_or_unknown` | unknown | `submission` {`submission_uncertain`, `timeout`, `no_response` ou `transport_error`} | idem |
| Sucesso confirmado | `transaction_succeeded` | accepted | `transaction` + `confirmation.status=SUCCESS` + link de tx do hash | — |
| Falha incluída no ledger | `transaction_failed` | rejected | `transaction` + `confirmation.status=FAILED` + link + causa | — |

Regras adicionais:

- **Só as duas classes de transação provam inclusão.** Um hash calculado localmente, um link, um erro da CLI, uma simulação rejeitada ou a falta de resposta nunca bastam. A reprodução do Codex B (simulação com `transaction.ledger=120`) agora é recusada.
- **`signed_offchain` é exclusivo de `presign_order`**, e `presign_order` nunca é execução.
- **A causa da rejeição precisa de base.** A rejeição tem `layer` (`contract`, `authorization`, `host`, `transaction`, `transport` ou `model`) e `basis` (`contract_error_code`, `host_diagnostic`, `rpc_status`, `reference_model` ou `none`). Valem quatro regras:
  - uma categoria **específica** (por exemplo, `mandate_revoked`) só é aceita com `contract_error_code` (com `contract_error`), `host_diagnostic` ou `reference_model`, este último só em `local_simulation`;
  - sem base, ou com `rpc_status`, a categoria tem que ser `inconclusive` ou `other`;
  - o código precisa mapear para a categoria declarada no mapa de erros tipados (A-08): `infra/testnet/error-map.v1.json`, derivado da ABI da TASK-004 e com status de candidato, que é o padrão de `evidence validate` e `feed build`; `--error-map` troca o arquivo;
  - as camadas permitidas dependem da classe: falha em ledger usa contract, authorization ou host; recusa de envio usa transaction ou transport.
- **Atomicidade:** em `result=rejected`, `state.before` e `state.after` precisam ser idênticos.
- **Aritmética:** em transferência aceita, saldo e allowance caem exatamente o valor, o saldo do destinatário sobe esse valor, o consumo do mandato sobe esse valor e a sequência avança 1, tudo sobre o mesmo mandato da operação.
- **Correspondência com o cenário:** quando há `scenario`, a operação precisa coincidir com o passo do modelo de referência em tipo, ator (em `submit_presigned`, o signatário da ordem), valor, destinatário, mandato, sequência e papel do contrato. Uma divergência torna a evidência inválida para aquele passo. Já uma divergência de **estado observado** em relação ao modelo é exibida (`state_matches_model=false`), e não escondida.
- **Fixtures:** `fixture=true` é recusado por padrão. `--allow-fixtures` serve só para testes e exemplos.

**Confirmação terminal (Fase 2):** o pipeline só registra uma escrita como sucedida com `getTransaction` igual a `SUCCESS` para o hash da tentativa corrente. A resposta é sanitizada, canonicalizada e guardada como `<sha256>.json` (`collector.py`), e é esse digest que a evidência cita em `confirmation.response_sha256`. A publicação (`mt7 feed publish`) reverifica cada confirmação contra a resposta guardada: digest, status, ledger e hash.

**Registro de vínculo (Fase 2 R1):** cada confirmação é um registro `mandate.testnet.confirmation/v1` com run, passo, tentativa, rede, o pedido `getTransaction{hash}`, a origem do hash (`cli_output`) e a resposta sanitizada. O digest do registro fica no manifesto, junto do próprio registro, e num arquivo `confirmations/<sha>.json` privado. O perfil estrito (retomada, preflight, `deploy validate`, publicação) revalida a cadeia inteira de cada escrita confirmada: a resposta precisa nomear o hash da tentativa, e uma resposta ou hash já vinculados a outra tentativa são recusados.

**Eventos do Gate (v1):** `events.py` aceita só eventos `contract`, de chamada bem-sucedida, do endereço exato do Gate, na rede do run, dentro de transação com `SUCCESS` provado pelo perfil estrito, com `v = 1` e as chaves documentadas. A identidade é (rede, contrato, hash, id original do evento). Há reconciliação com `grant`/`state`. O indexador de laboratório dos testes Rust não é usado.

**Store de eventos (Fase 2 R2, F-03):**

- **Separação:** um arquivo por (rede, Gate), `events.<rede>.<Gate>.json`.
- **Entrada operacional:** `Ingestor.from_manifest`, que exige o manifesto integralmente validado (plano e seu digest, rede, run e digest do manifesto publicado) e obtém o Gate do deploy comprovado.
- **Páginas:** cada página informa `from_cursor` e `next_cursor`, que são opacos e só comparados por igualdade. Uma página fora de ordem ou obsoleta é recusada sem retroceder o cursor. A reentrega da última página é reconhecida. A página é aplicada inteira ou nada.
- **Persistência:** eventos aceitos (com a forma bruta), rejeições deduplicadas (motivo, cursor e índice de origem), cursor, geração e digest das provas são gravados juntos, com digest do estado, escritor único e troca atômica com fsync.
- **Restauração:** todo evento é revalidado contra as provas atuais.
- **Base persistida (R3, F-03-R2):** cada atualização roda sob o lock e começa relendo o checkpoint gravado. Existência, schema, rede, Gate, geração, cursor, digest do estado e digest dos bytes precisam ser os da base que a instância carregou. Se outra instância gravou antes, se o arquivo sumiu ou foi trocado, nada é gravado (`StaleCheckpoint`) e a instância fica invalidada.
- **Falha de armazenamento:** antes da troca do arquivo, disco e memória ficam como estavam e a instância continua utilizável. Depois da troca (por exemplo no fsync do diretório), o disco já tem o estado novo: a instância é invalidada. Uma instância invalidada recusa qualquer uso, inclusive leitura do cursor, até `reload()`, que relê e revalida tudo. A reentrega da página em seguida é idempotente.
- **Reconciliação:** uma rejeição de evento do próprio Gate bloqueia a reconciliação.

**Status de deployment (R2):** `deployment_status` aplica o perfil estrito antes de resumir, e um manifesto sem provas é recusado em vez de aparecer como `verified`.

**Limite:** o validador confere forma, coerência e correspondência, mas não prova que uma transação existe. A prova é a resposta terminal de `getTransaction` (cujo SHA-256 fica registrado) e o explorer. O coletor definitivo, que constrói evidências a partir dessa resposta, depende do A-06 e de autorização de rede.

## 3. Sanitização

`mt7 evidence sanitize` e a varredura obrigatória antes de persistir manifestos removem:

- seeds Stellar (`S` + 55 base32);
- user-info em URLs;
- query params de credencial;
- headers `Authorization` e `X-API-Key`;
- valores rotulados `secret`, `private key` e `password`;
- mnemônicos rotulados, ou valores formados inteiramente por 12 a 24 palavras;
- caminhos `/Users/<nome>` e `/home/<nome>`;
- valores de chaves sensíveis.

A operação é idempotente. Hashes, contract IDs, endereços G e a passphrase pública são preservados.

Limites conhecidos: um mnemônico solto em texto livre sem rótulo não é detectado, e chaves hex não rotuladas não são redigidas. Por isso, as evidências devem ser construídas a partir de dados estruturados, nunca de logs brutos. A chave `authorization` é sensível para o sanitizador, e por isso a ordem pré-assinada usa o nome `offchain_order`.

## 4. Feed para o frontend

Contrato completo, exemplos e regras para o consumidor: [TASK-007-FEED-INTEGRATION.md](TASK-007-FEED-INTEGRATION.md).
