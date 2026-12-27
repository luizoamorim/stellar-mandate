# TASK-007 · Fase 2 R3 · Remediação final F-03-R2

Data: 26/12/2026. Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`, sem `git add`, commit, merge ou push.

Esta rodada responde ao parecer de commit da R2 do Codex B (interno, não distribuído). Ele aprovou N-01, a integração v2 offline, o produtor C-01, a seleção Git e a privacidade, e reteve o commit por um único impedimento técnico: **F-03-R2**, perda de progresso já persistido no store de eventos. As aprovações foram preservadas: nada em namespace, contratos, artefatos, contrato de dados C-01 ou fixtures compartilhadas mudou.

**Entrada:** 164 arquivos, captura `0156b250…`, idêntica à revisada pelo Codex B.

## 1. F-03-R2 · persistência (Codex B §4)

**Causa.** `Ingestor.ingest_page` conferia cursor e geração contra a memória (`self.state`). O lock de `_commit` serializava só a troca do arquivo, sem reler o que estava gravado. Duas consequências reproduzidas pelo Codex B:

- **Controle A:** duas instâncias da mesma fonte. A grava A e B (geração 2, dois eventos). B, ainda com a memória da geração 0, grava a página A e a geração 1 por cima. O segundo evento some.
- **Controle B:** um só escritor. O fsync do diretório falha depois do `os.replace`. O disco tem B, a memória ficou em A, e a reutilização do objeto grava C com um evento.

**Correção** (`events.py`):

| Critério do parecer | Implementação |
| --- | --- |
| Conferir a base persistida sob o mesmo lock da atualização | `ingest_page` adquire `durable.exclusive_writer` antes de qualquer decisão e chama `_verify_base()`. O reconhecimento de reentrega também é decidido depois dessa verificação |
| Existência, fonte, rede, Gate, geração, cursor e digest | `_verify_base` relê o arquivo e confere: existência igual à da base (arquivo que sumiu, ou criado por outro escritor), schema, `network_sha256`, `gate_id`, `generation`, `cursor`, `state_sha256` contra o digest da memória e o SHA-256 dos bytes contra a base carregada ou gravada por esta instância |
| Recusar atualização baseada em estado antigo | Qualquer diferença gera `StaleCheckpoint`; nada é gravado |
| Exigir recarga consistente após divergência | A instância fica invalidada. Toda operação, inclusive ler `cursor`, `generation`, `events()` e `rejections()`, é recusada até `reload()`, que relê e revalida tudo (digest, ordinais e cada evento contra as provas atuais). Um `reload()` que falha mantém a instância invalidada |
| Erro depois da substituição do arquivo | Em qualquer exceção de `atomic_write_bytes`, o arquivo é relido sob o lock. Se não for exatamente a base, a troca aconteceu (ou o estado é incerto) e a instância é invalidada. Se for a base, a falha foi anterior à troca e a instância continua utilizável, como antes |

A memória só avança depois da gravação, junto com a nova base (SHA-256 dos bytes gravados).

**Limites:**

- o lock é consultivo (`flock`) e local. Protege escritores que usam este código no mesmo sistema de arquivos, não cópias manuais do arquivo;
- uma cópia manual de um checkpoint mais antigo e íntegro por cima do atual é detectada por uma instância aberta. Uma instância nova a aceitaria, porque não há histórico externo. Restaurar backup é decisão do operador;
- a ingestão contínua continua não liberada: depende da forma real de `getEvents`, da semântica dos cursores, da ordem dentro do ledger, de I-03 e de autorização própria.

### Regressões (`tests/testnet/test_phase2_r3.py`, `StaleBaseF03R2`, 6 testes)

- **Controle A do Codex B, literal:** duas instâncias criadas antes da primeira página. A tentativa antiga é recusada, os bytes do disco não mudam, e os dois eventos, o cursor B, a geração 2 e a rejeição sobrevivem. A instância antiga recusa leitura e até uma continuação válida até `reload()`. Depois da recarga, a página obsoleta é recusada, a reentrega é idempotente, a continuação funciona, a outra instância fica obsoleta e também se recupera. Ao final: 6 eventos, geração 4, rejeição preservada e deduplicada (contagem 2).
- **Controle B do Codex B, literal:** `OSError` no fsync do diretório depois da troca. O disco tem B com dois eventos. A reutilização (página vazia A → C, `expected_generation=1`) é recusada, e o disco conserva evento, cursor, geração e rejeição. Após `reload()`, a reentrega é idempotente e a continuação chega a 6 eventos.
- **Falha antes da troca** (`os.replace` e `os.fsync`): disco e memória intactos, e a instância continua utilizável.
- **Checkpoint removido, restaurado de backup mais antigo, ou com bytes diferentes e campos iguais:** todos recusados. O arquivo removido nunca é recriado a partir da memória. Um `reload()` que falha mantém a instância invalidada.
- **Memória adulterada** (cursor; evento removido): detectada sob o lock.
- **Verificação e gravação sob o mesmo lock**, inclusive na reentrega.

## 2. I-04 · execução interrompida (Codex B §5)

O parecer observou que `unknown_runs` só via `status == "unknown"`. Uma escrita `running` deixada por um processo morto não bloqueava outro run, e a reavaliação só acontecia na criação. Dentro do escopo local:

- **`pipeline.uncertain_runs`** classifica as escritas de outros runs da mesma rede:
  - `unknown`: sem resposta terminal;
  - `interrupted`: passo de **escrita** `running` num run sem lock vivo. Conta como incerto. Passos offline ou de leitura `running` continuam seguros para repetir e não entram;
  - `in_progress`: passo de escrita `running` num run cujo lock (`runs/<id>/.lock`, pid) pertence a um processo vivo (`run_active`).
- **Criação e retomada** passam pela mesma regra (`Pipeline._other_runs_guard`):
  - escrita em andamento: recusa, sem possibilidade de reconhecimento;
  - `unknown` ou `interrupted` ainda não reconhecidos por este run: recusa, salvo `--acknowledge-unknown RUN_ID`;
  - o reconhecimento fica gravado uma vez em `acknowledged_unknown`, e na retomada também como evento no histórico;
  - um reconhecimento já gravado não é pedido de novo. Uma escrita incerta nova no mesmo run exige novo reconhecimento;
  - reconhecer um run sem escrita incerta continua sendo erro.
- **`deploy resume`** ganhou `--acknowledge-unknown`. Sem ela, a retomada ficaria impossível depois de surgir uma incerteza em outro run.

**O que não muda:**

- a relabelagem `running` → `unknown` no próprio manifesto continua acontecendo ao retomar o run original, que então segue para `deploy reconcile`;
- reconhecer não transforma a tentativa antiga em sucesso nem em falha, e abandonar um run não desfaz efeitos;
- o lock de run é um arquivo com pid, válido só nesta máquina e neste diretório de estado;
- I-04 continua bloqueando os uploads. Nenhuma operação de rede foi habilitada.

**Regressões** (`OrphanRunningI04`, 4 testes): escrita órfã conta como `unknown` e o passo offline órfão não; lock vivo é escrita em andamento e não pode ser reconhecida, enquanto um pid morto volta a ser órfão; a retomada reavalia os outros runs; e a CLI aceita `--acknowledge-unknown` em `run` e em `resume`.

## 3. Documentação (Codex B §§1, 4 e 7)

| Ponto | Correção |
| --- | --- |
| Afirmação sobre falha de armazenamento | R2 §2, §000 das dependências, EVIDENCE e a docstring de `events.py`. A falha antes da troca não avança nada; a falha depois da troca invalida a instância |
| Necessidade de recarga do checkpoint | §000 (limitações), EVIDENCE e docstring |
| Contagem dos testes de eventos | Errata no topo do relatório R2 e no próprio §2: `EventStoreF03` tem 10 testes, não 11. Total da R2: 6 + 10 + 2 + 1 + 1 + 7 = 27 |
| Referência histórica ao R-04 | O comentário do plano não diz mais "under independent review" e cita o encerramento (Codex A TASK-004_FINAL `PASS`); revisão `phase-2-r3-offline`. O mesmo ajuste foi feito no comentário de `error-map.v1.json`, que não entra em nenhuma fixture |
| Situação de I-04 | §000, RUNBOOK (passo de reconciliação) e este §2 |

## 4. Validação

| Verificação | Resultado |
| --- | --- |
| Suíte local | 334 OK: os 324 anteriores preservados, sem alteração de nenhum teste existente, e 10 novos |
| Cópia limpa, Python 3.14.2 | 334 OK, 0 skips (`env -i`, HOME e TMPDIR vazios, repositório git temporário); nenhum diretório privado criado |
| Cópia limpa, Python 3.9.6 | 334 OK, 0 skips, mesmas condições |
| Mutações | R1 10/10, Fase 2 13/13, Fase 2 R1 19/19, Fase 2 R2 26/26 (dois padrões atualizados para o código novo, mesmas mutações) e Fase 2 R3 24/24 (14 de F-03-R2, 10 de I-04 e CLI). Todas detectadas |
| Namespace | `deploy predict` padrão: `v2`, `plan_default`; IDs `CA4V32LYGSC3…`, `CCGFQPP6PBOB…`, `CB433R5ZDDKM…`, `CBVJLGBWWPZ3…`, iguais aos da R2 e do Codex B |
| Hashes dos contratos (`task-005`) | `16d7c3a9…` demo_identity, `ceee1960…` executor, `f7871d1a…` mandate_gate, `60b45ce3…` rwa_token. `check-set` task-004 e task-005 com saída 0 (ABI formato 2, eventos v1, pin `3cd365e5…`) |
| Plano | 68 passos (30 locais, 23 leituras, 15 escritas), `network_writes_allowed=false`, bloqueios I-01, I-02, I-03, I-04, P2-IDENTITIES e P2-ONLINE. SHA-256 canônico `ab28e538b949ed34ec3b1547ab5c3a37e3bf897476ca94d6cc635a067210f2a0` (era `ae85b38b…`). A diferença está só em `_comment` e `revision`; nenhum passo, contrato, salt ou bloqueio mudou |
| C-01 | 22 casos, 44/44 vereditos (produção aceita só `ok-empty`; com fixtures, `ok-empty` e `ok-complete-fixture`). `check-delivery` do `ok-empty` com saída 0 e do `crlf` com saída 9 |
| Feed vazio | `feed validate --public --digest` com saída 0, kind `empty`. `public/feed.v1.json` com 28 592 bytes e SHA-256 `dcd23a42…`, igual ao sidecar. O exemplo `ok-empty` mantém `dab7b4bc…` |
| Fixtures compartilhadas | `infra/testnet/examples/**` byte a byte iguais à R2 |
| `schema check`, `scenarios check`, `deploy plan` | saída 0 |

## 5. Seleção Git, privacidade e inventário

- **Arquivos alterados desde a R2:** `scripts/testnet/mandate_testnet/{events,pipeline,cli}.py`, `infra/testnet/{deploy-plan,error-map.v1}.json`, `docs/TASK-007-{DEPENDENCIES,EVIDENCE,RUNBOOK,PHASE-2-R2-REPORT}.md`.
- **Arquivos novos:** `tests/testnet/test_phase2_r3.py` e este relatório.
- **Seleção:** 166 arquivos (12 → 13 docs, 99 infra, 24 scripts, 29 → 30 tests). `git ls-files --others --exclude-standard` coincide com o inventário; nenhum arquivo ignorado, link simbólico, `__pycache__`, `target` ou modificação rastreada; `mt7` e `run.sh` executáveis.
- **Privacidade:** a busca por caminhos pessoais, e-mails, chaves privadas e seeds só acha os exemplos sintéticos de sanitização e documentação já conhecidos. `~/.config/stellar-mandate` não existe.
- **Snapshot** (`find scripts/testnet infra/testnet tests/testnet docs -type f | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256`): ver a mensagem de entrega. O valor não cabe neste arquivo, que faz parte do conjunto.

## 6. Proposta de commit (aguarda autorização)

```
git add docs/ infra/ scripts/ tests/
git commit -F- <<'MSG'
TASK-007: offline Testnet infrastructure (phase 2 R3 candidate)

Stdlib-only mt7 pipeline, deploy plan (68 steps, writes locked), artifact
sets task-004 and task-005 (package v2, events v1), strict manifests with
confirmation records, namespace v2 resolution, durable event store per
(network, Gate) with base verification under the writer lock, I-04 guard
for unknown and interrupted writes, C-01 feed delivery by pointer, JSON
schemas, fixtures and offline tests.

No network access, identities, funding or deployment.

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
MSG
```

Só após autorização da coordenação. Nenhum arquivo fora de `docs/`, `infra/`, `scripts/` e `tests/`; nenhum arquivo rastreado alterado.

## 7. O que continua bloqueado

- I-01: integração dos branches e rebuild idêntico;
- I-02 e I-03: ensaio e simulação autorizados;
- I-04: política de recuperação antes da primeira escrita;
- A-05 e P2-IDENTITIES: identidades por papel;
- P2-ONLINE: parâmetros de ledger;
- preflight somente leitura e deployment: autorizações próprias;
- leitor do ponteiro no frontend (Claude C) e ativação pública;
- commit: autorização da coordenação.
