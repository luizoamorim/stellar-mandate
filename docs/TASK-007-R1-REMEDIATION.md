# TASK-007 · Fase 1 · R1 · Relatório de remediação

> **Registro histórico da R1.** Prevalecem [TASK-007-PHASE-2-R2-REPORT.md](TASK-007-PHASE-2-R2-REPORT.md) e [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md) §000: namespace padrão `v2` (`v1` reservado), `never_signed` removido, R-04 encerrado, I-04 aberto.

Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`. Responde à revisão independente do Codex B (`~/Downloads/TASK-007-INDEPENDENT-REVIEW.md`, veredito `PASS_OFFLINE_WITH_CONDITIONS`).

Toda a remediação foi offline:

- sem `--online`, RPC, identidades, chaves, funding, escrita de rede, deploy, commit ou push no projeto;
- sem alteração de contratos ou frontend;
- arquivos modificados ou criados só em `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`.

## 1. Achados e correções

| Achado | Correção | Evidência (teste) |
| --- | --- | --- |
| **P0-01** Prontidão confundida com autorização | O preflight agora tem cinco níveis cumulativos: `infrastructure_prepared`, `contracts_built`, `configuration_validated`, `deployment_authorized` e `deployment_confirmed`. `deployment_ready` foi removido. `contracts_built` exige quatro papéis com pacote `cdylib` declarado e WASM v1 válido (≥ 64 bytes), em arquivos distintos e com bytes distintos. Bloqueios, PENDING, comandos incompletos, ABI indecisa e *drift* de toolchain impedem `configuration_validated` | `test_preflight.Levels.test_reviewer_repro_generic_cdylib_and_empty_files_is_not_ready` reproduz exatamente o caso do revisor; o resultado agora é `contracts_built=false` |
| **P0-02** Classificação declarada e travas | O efeito de cada comando é **derivado do argv** (`stellar_cli.classify`) e precisa ser igual ao declarado. `contract invoke` só é leitura com `--send=no`. Comando desconhecido ou de efeito indeterminado é recusado. Comando incompleto só existe bloqueado. Agora há oito travas, reavaliadas antes de **cada** escrita, inclusive na retomada: árvore limpa, mesmo commit, RPC revisado, plano completo, deployer confirmado e artefatos re-hasheados se somaram às travas anteriores | `test_pipeline.Classification`, `PlanValidation.test_read_declaration_cannot_hide_a_submission`, `CommittedPlan.test_reads_never_submit_and_bootstrap_is_split`, `WriteGuard.*` |
| **P0-03** Credenciais dentro do repositório | Tudo o que é privado foi para `$HOME/.config/stellar-mandate/testnet/` (identidades, `env`, estado, logs e HOME da CLI). Essa localização é validada: caminho real, fora de qualquer worktree, sem sobrepor a configuração global, 0700/0600, dono atual, sem symlink. `MT7_ALLOW_NETWORK_WRITES` só é aceito do processo, e o arquivo é recusado. Locais legados no repositório fazem o preflight falhar. Nenhuma credencial foi criada | `test_config.PrivateDirectory.*`, `LocalOverrides.test_env_file_cannot_unlock_writes_or_relocate`, `test_preflight.Isolation.*` |
| **P0-04** Simulação, envio, pendente, rejeição e confirmação | Agora são sete classes. `offchain_authorization` e `submission_rejected` são novas. `pending_or_unknown` passa a separar `submitted_unconfirmed` de `submission_uncertain`. Inclusão em ledger só nas classes de transação, com `confirmation` terminal de `getTransaction` (status, ledger e SHA-256 da resposta). A rejeição registra camada e base, e uma categoria específica só é aceita com causa sustentada. O schema completo é aplicado ao documento | `test_evidence.Classes.test_reviewer_repro_simulation_with_inclusion_ledger_refused` (simulação com `transaction.ledger=120` agora é recusada) e as demais regras por classe |
| **P0-05** Integridade do feed | Correlação obrigatória de cenário, passo, operação, ator, valor, destino, mandato, sequência e papel com o modelo. Evidências órfãs ou duplicadas são recusadas. Há precedência entre tentativas, e a evidência de rede exige um manifesto válido de deployment `verified` com os mesmos contract IDs, com um run por cenário. `validate_feed` aplica o JSON Schema completo e **recalcula** todos os campos derivados | `test_scenarios_feed.Feed.test_reviewer_repro_wrong_association_refused`, `test_reviewer_repro_contradictory_feed_refused` e `test_every_derived_field_is_rechecked` |
| **P1-01** Pré-assinatura sem representação | Resultado `signed_offchain` e classe `offchain_authorization`, sem selo de ledger. Os passos `executable=false` têm cobertura separada. `order_binding_verified` e `ordering_verified` aparecem para C.5 e D.4 | `Feed.test_fixture_feed_facts`, `test_ordering_contradiction_is_visible` |
| **P1-02** Ordem de bootstrap e verificação | A ordem decidida é Demo Identity → MandateGate → `Executor.__constructor(gate)` (WrongWiring) → RWA Token. Os bytes de cada contrato são verificados logo após sua criação, e os vínculos (`--send=no`) antes de qualquer configuração. Elegibilidade inclui o titular, e há um passo por transação. O passo de aprovação administrativa do Executor foi removido. Dependências explícitas: placeholders `{out:…}` exigem dependência declarada | `CommittedPlan.test_decided_initialisation_order`, `test_executor_constructor_and_explicit_dependencies`, `test_executor_argv_with_fake_manifest` (argv efetivo com CLI falsa) |
| **P1-03** Independência offline | A derivação usa só o endereço **público** (`--deployer-address`, `mt7 deploy predict`). `confirm_deployer` confere a identidade antes da primeira escrita. O build roda com `CARGO_NET_OFFLINE=true` e `--locked` | `CommittedPlan.test_derivation_needs_only_the_public_address`, `test_strkey_cli.CliIsolation.test_env_is_scrubbed` |
| **P0 manifesto** Reconciliação | Novo estado `failed_onchain`. `succeeded` exige `tx_hash` e `ledger` e aplica as expectativas originais (ID implantado igual ao previsto). `not_submitted` exige base (`never_signed` ou `tx_expired_not_found` com `checked_ledger`). O hash informado precisa coincidir com o que a CLI imprimiu. `attempts_log` guarda cada tentativa | `test_pipeline.Interruption.*` |
| **P1 manifesto** | O manifesto é comparado com o plano (modo, tipo, dependências) e vinculado ao diretório (`run_id`). Na retomada: troca de commit recusada após o início das escritas; deployer fixo; hash do binário `stellar` fixo; expectativas reaplicadas aos passos já concluídos. Um writer por diretório de estado. Escrita com 0600 e `fsync` do diretório | `test_pipeline.Consistency.*`, `Interruption.test_one_writer_per_state_directory` |
| **P2** | O contexto Git obrigatório está documentado, e a mensagem de erro orienta. A referência ao teste em `scenarios.v1.json` foi corrigida para `test_scenarios_feed.py`. Os vetores completos dos sete cenários viraram testes permanentes, com saldo por destinatário | `Scenarios.test_reviewer_vectors_are_reproduced`, `test_committed_spec_is_consistent` |
| §4 Isolamento | Um host aceito só por extensão local fica marcado como não revisado e bloqueia escrita e evidência. A CLI roda com HOME dedicado (`<private>/cli-home`), exceto no build. O hash do binário é registrado | `LocalOverrides.test_rpc_override_must_be_allow_listed_and_is_marked_unreviewed`, `HappyPath.test_full_run_records_everything_and_isolates_cli` |

## 2. Inicialização reconciliada com as decisões

```
1  precompute   derive_contract_ids (endereço público) ─► confirm_deployer
2  Demo Identity     deploy ─► record ─► fetch ─► compare           (construtor: A-02)
3  MandateGate       recebe Executor/Token PREVISTOS ─► … ─► compare (construtor: A-02)
4  Executor          __constructor(gate = Gate real) ─► WrongWiring se divergente ─► … ─► compare
5  RWA Token         … ─► compare                                    (construtor: A-02)
6  verify_wiring_gate / _executor / _token   (leitura --send=no; A-06)
7  set_eligible ×3 ─► mint 1000 ─► approve 400 ─► issue M-01 ─► issue M-02 ─► post_deploy_state_check
```

A ABI definitiva não foi inventada. Só `Executor.__constructor(gate)` está concreto, porque foi decidido. Os construtores de Demo Identity, MandateGate e RWA Token e todas as invocações continuam `blocked_by` (A-02, A-03, A-04 e A-06). As propostas da TASK-004 ficam registradas como notas no plano. `check_interfaces` vai conferir os parâmetros na interface compilada antes de qualquer passo de rede. O plano tem 41 passos: 22 bloqueados e 11 comandos incompletos intencionais, além de `network_writes_allowed=false`.

## 3. Feed da TASK-010

O `mandate.testnet.feed/v1` está estável a partir da R1: acréscimos só opcionais, e mudanças incompatíveis geram v2. Para o Claude C:

- documentação de integração: [TASK-007-FEED-INTEGRATION.md](TASK-007-FEED-INTEGRATION.md);
- schema: `infra/testnet/schema/feed.v1.schema.json`;
- feed vazio válido: `examples/feed.empty.json`;
- feed sintético: `examples/feed.fixture.json`, com todas as classes, `FIXTURE-*`, `feed_kind=fixture` e recusado por padrão;
- comando de validação: `mt7 feed validate`.

Os exemplos são gerados por `tests/testnet/fixtures_gen.py`, e um teste garante a igualdade com os arquivos commitados.

## 4. Decisões

Estado das 27 pendências em [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md): 3 decididas (A-02 em parte, D-01, D-08), 14 recomendadas e 10 pendentes (A-01, A-03 a A-08, C-01, D-03, D-10).

## 5. Ocorrência histórica "1 failed"

**Causa identificada.** O histórico desta sessão ainda contém o comando. Foi a **primeira** execução completa da suíte, em 2026-12-24 às 18:49:37 UTC, logo após a criação de `tests/testnet/run.sh`:

```
cat > tests/testnet/run.sh <<'EOF' … EOF
chmod +x tests/testnet/run.sh && tests/testnet/run.sh 2>&1 | tail -25
```

Resultado: `Ran 128 tests … FAILED (failures=1, errors=1)`. As duas falhas tinham a mesma raiz:

- **Erro** em `test_evidence.Classes.test_transaction_classes_need_hash_ledger_and_matching_link`: `TypeError: 'in <string>' requires string as left operand, not NoneType` em `evidence.py` (`tx.get("hash", "~") in l.get("url")` com `transaction.hash = None`).
- **Falha** em `test_cli.Wrapper.test_evidence_validate_exit_codes`: `AssertionError: 1 != 9`. O mesmo `TypeError` escapava do validador e o wrapper saía com 1 em vez de 9.

A correção aconteceu ainda na fase 1, com verificação de tipo de `transaction.hash` e dos subobjetos antes das regras. Foi o bug registrado no relatório da fase 1, e todas as execuções seguintes deram 128 OK. Nada indica relação com mutação, com o bloqueio esperado (exit 4) ou com o contexto Git.

As duas falhas que o Codex B reproduziu (códigos 2 em vez de 4 e 5) têm outra causa: cópia sem `.git`. Isso foi documentado no runbook, e a mensagem de erro agora orienta.

**Reprodução limpa atual:** a cópia limpa só com o escopo e os quatro pré-requisitos do HEAD, num Git descartável no scratchpad, com `env -i` e HOME/TMPDIR vazios, roda **210/210 OK** em Python 3.14.2 e 3.9.6, sem skip (§6).

## 6. Verificações executadas

| Verificação | Resultado |
| --- | --- |
| `tests/testnet/run.sh` no worktree (Python 3.14.2) | 210 testes, OK |
| idem com `/usr/bin/python3` 3.9.6 | 210 testes, OK |
| Cópia limpa (55 arquivos do escopo + `.gitignore`, `Cargo.toml`, `Cargo.lock`, `src/lib.rs` do HEAD; repositório Git descartável no scratchpad; `env -i`, HOME/TMPDIR vazios) | 210/210 OK em 3.14.2 e em 3.9.6; nenhum skip; HOME continuou vazio |
| `mt7 preflight` (cópia limpa) | exit 0; só `infrastructure_prepared=yes`; pass=18 warn=0 fail=0 blocked=6 |
| `mt7 preflight` (worktree, árvore suja) | exit 0; `infrastructure_prepared=yes`; `auth.git_clean: fail` |
| `--require` em cada nível acima do primeiro e `--require-deploy-ready` | exit 4 em todos |
| Ensaio de retomada pela CLI | `deploy run` exit 4 (build_wasm, A-01); `deploy resume` exit 4; `deploy validate` consistente; segundo `run` com o mesmo id exit 5; `--state-dir` dentro do repositório exit 2; diretório de estado, run e manifesto em 0700/0600; diretório privado **não** criado |
| Testes de retomada | `test_pipeline.Interruption` (9) e `Consistency` (14): interrupção em escrita leva a `unknown`; reconcile com `succeeded`, `failed_onchain` e `not_submitted`; reexecução de leitura; locks |
| `mt7 scenarios check`, `mt7 schema check` | 7 cenários consistentes; schemas commitados iguais aos gerados |
| `mt7 feed validate` | `feed.empty.json` válido; `feed.fixture.json` recusado (9) por padrão e válido com `--allow-fixtures` |
| Mutação (10 proteções desativadas, uma por vez, em cópia temporária) | todas detectadas: WASM vazio aceito, invoke sempre leitura, trava de árvore limpa, recálculo do feed, transação em classe não-transação, correspondência, unlock por arquivo, diretório privado no repositório, reconcile sem fatos terminais, dependência de placeholder |
| Escopo | `git status`: só arquivos novos nas quatro áreas autorizadas (56); nenhum arquivo rastreado alterado; sem `__pycache__`. Um `target/testnet/` vazio, criado no meio da R1 por uma versão intermediária do `--state-dir` (fazia `mkdir` antes de validar), foi removido com `rmdir`; o código final valida antes e o teste não o recria |

Identificador do snapshot do escopo: fórmula do revisor (`find scripts/testnet infra/testnet tests/testnet docs -type f | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256`), com 56 arquivos. O valor está no relatório da R1 no chat e muda a cada edição.

## 7. Arquivos

- **Novos:**
  - `scripts/testnet/mandate_testnet/{schemas,jsonschema_lite}.py`;
  - `tests/testnet/fixtures_gen.py`;
  - `infra/testnet/examples/evidence.{offchain_authorization,submission_rejected,pending_or_unknown}.fixture.json`, `feed.empty.json`, `feed.fixture.json`;
  - `docs/TASK-007-FEED-INTEGRATION.md`, `docs/TASK-007-R1-REMEDIATION.md`.
- **Alterados:**
  - `scripts/testnet/mandate_testnet/{config,stellar_cli,preflight,pipeline,manifest,evidence,scenarios,cli}.py`;
  - `infra/testnet/{network.testnet.json,env.testnet.example,identities.json,deploy-plan.json,scenarios.v1.json}`;
  - `infra/testnet/schema/*.json` (regenerados);
  - as quatro evidências sintéticas anteriores (regeneradas);
  - `tests/testnet/{_support,test_config,test_preflight,test_pipeline,test_evidence,test_scenarios_feed,test_cli,test_strkey_cli}.py`;
  - `docs/TASK-007-{PHASE-1-INFRASTRUCTURE,RUNBOOK,EVIDENCE,SCENARIOS,DEPENDENCIES,PHASE-1-REPORT}.md`.
- **Removido:** `infra/testnet/examples/feed.phase1.json`, substituído por `feed.empty.json`.
- **Inalterados:** `mt7`, `run.sh`, `{__init__,__main__,errors,proc,rpc,artifacts,strkey,sanitize}.py`, `toolchain.json` e `test_artifacts.py`.

## 8. Pendências restantes

- **Claude A / TASK-004:**
  - A-01 (quatro `cdylib` e artefatos);
  - A-02 (construtores de Identity, Gate e Token; teste Wasm de Gate válido e divergente);
  - A-03 (decimais, funções de elegibilidade, `mint` e `approve`, janela de validade);
  - A-04 (issue, revoke, tuplas);
  - A-05 (tipo de conta);
  - A-06 (leituras);
  - A-07 (baseline);
  - A-08 (mapa de erros tipados).
- **Claude C:** C-01 (destino e entrega do feed) e confirmação de C-02, C-04 e C-05.
- **Decisões:** D-03 (pagador e submissor), D-10 (fixação do toolchain em mudança separada), confirmação de D-02, D-05, D-07 e D-11.
- **Ainda não implementado por depender de ABI e autorização de rede:**
  - coletor de evidências a partir de `getTransaction`;
  - argumentos e invocações reais;
  - confirmação do formato JSON de `contract info interface` contra um WASM real;
  - verificação online da rede observada.
- **Limites conhecidos:**
  - a durabilidade após queda de energia foi tratada com `fsync` do arquivo e do diretório, mas não foi demonstrada;
  - o validador não prova a existência de transações, apenas forma, coerência e correspondência.

Deployment continua **não autorizado**. Qualquer atividade de rede exige decisão separada.
