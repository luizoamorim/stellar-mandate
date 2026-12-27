# TASK-007 · Fase 2 (offline) · Relatório

> **Registro histórico da Fase 2.** Prevalecem [TASK-007-PHASE-2-R2-REPORT.md](TASK-007-PHASE-2-R2-REPORT.md) e [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md) §000: namespace padrão `v2` (`v1` reservado), `never_signed` removido, R-04 encerrado, I-04 aberto.

Data: 24/12/2026. Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`, sem commit.

Responde ao parecer do Codex B `~/Downloads/Mandate-TASK-007-R1-Codex-B.md` (`PASS_OFFLINE_WITH_CONDITIONS`), seguindo a sequência da §10.

Tudo foi offline:

- sem `--online`, RPC, identidades, chaves, funding, deploy, commit ou push;
- travas de escrita fechadas (`network_writes_allowed=false`);
- contratos e frontend intocados.

Da árvore do Claude A só houve leitura: o conjunto de artefatos foi importado por cópia verificada de `evidence/task-004/`. Arquivos alterados apenas em `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`.

## 0. Reconciliação com o snapshot revisado

O Codex B revisou o snapshot da R1 (`f3118bd3…`, 56 arquivos). Ele também viu uma alteração posterior do `pipeline.py` (o leitor que tolera a linha `ℹ️`). Antes desta fase já tinha sido feita a preparação da integração com a TASK-004 ([TASK-007-TASK-004-INTEGRATION.md](TASK-007-TASK-004-INTEGRATION.md)). Não refiz nada do que já estava concluído:

| Condição do parecer | Situação de entrada | Ação nesta fase |
| --- | --- | --- |
| Leitor do spec com linha informativa (§6.1) | feito na integração (stdout separado de stderr) | mantido; acrescentada a extração **direta do binário** |
| Construtores reais e `--cfg` (§6.2) | feitos | mantidos |
| Leituras 31–33/41 desdobradas (§6.3) | 15 leituras | +2 (`name`, `symbol`) e prova formal do Executor no lugar do comando incompleto |
| Mapa de erros no `feed build` (§6.4) | feito | agora **obrigatório** para publicar |
| Relayer como 8º papel (§6.4) | feito | mantido |
| Caminho de build × registro (§6.1) | parcial | origem única: conjunto de artefatos versionado no escopo |
| Salts (§6.2) | rótulos da TASK-004 com namespace | mantido, e o salt efetivo e o rótulo agora ficam no manifesto (ver §3) |

**Entrada congelada:** 59 arquivos, snapshot `9a242ff2195f6b0a2b214f8f218289a53bf91bfc4043be626fa6548b8e12c69a`. Rodou 230/230 em Python 3.14.2 e em 3.9.6, sem skip e com HOME vazio ao final.

## 1. Artefatos: origem única e verificação integral (P0-01 residual, §6.1)

- **Conjunto versionado** `infra/testnet/artifacts/task-004/`, com os quatro WASM, `artifact-set.json` (status `candidate`) e `abi/<papel>.json`.
  - A importação foi feita por `mt7 artifacts import-set`, que copia apenas se cada arquivo bater com a lista publicada (`evidence/task-004/artifacts.txt`, SHA-256 e tamanho).
  - Cada arquivo também precisa ser um módulo WASM bem formado, com `contractspecv0` decodificável.
  - O plano lê `contracts.<papel>.artifact` e `expected` desse conjunto, numa fonte única testada.
- **ABI extraída dos binários** (`wasm.py`, Python puro):
  - percorre as seções do módulo e recusa id desconhecido, seção que excede o arquivo, LEB128 truncado e seção obrigatória ausente;
  - decodifica o XDR de `contractspecv0`, `contractenvmetav0` e `contractmetav0`.
- **Concordância tripla** nos quatro binários: a ABI decodificada é igual à de `stellar contract info interface` (CLI 28.1.0, local) e à dos specs publicados pelo Claude A. A igualdade cobre funções, tipos, structs, uniões, enums de erro e eventos.
- **Metadados embutidos:** `rsver 1.100.1`, `rssdkver 28.0.0#…`, `cliver 28.1.0#…` e protocolo de interface **28**. `verify_set` exige que batam com o `toolchain.json`.
- **Verificação integral:** todo o conjunto é comparado com a referência, e não só os nomes do construtor.
  - No preflight, `contracts_built` exige módulo bem formado, hash esperado, ABI integral, protocolo e metadados de toolchain.
  - No pipeline, `check_abi_offline` decodifica os bytes registrados e `check_interfaces` compara a interface extraída pela CLI.
- **Controles do revisor** (agora recusados):

  | Caso | R1 | Fase 2 |
  | --- | --- | --- |
  | Executor de 78 bytes com cabeçalho v1 e corpo inválido | `contracts_built=yes` | recusado (`malformed WASM: unknown section id 42`) |
  | Caminhos de Executor e Token trocados | `contracts_built=yes` | recusado (hash esperado e ABI do papel) |
  | `gate: Address` → `u32` | aceito (`[gate]`) | recusado (`functions.__constructor` diverge) |
  | Arquivo vazio, idêntico, compartilhado ou não-WASM | recusado | recusado |

- **Reprodutibilidade:** `rebuild_wasm` mais `compare_rebuild` continuam no plano, bloqueados por I-01 (as fontes da TASK-004 não estão neste branch). A presença dos crates passou para `configuration_validated`: os bytes válidos estão integrados, e a reprodutibilidade é uma condição de configuração.

## 2. Plano completo (§6.3, §10.3)

O plano agora tem **65 passos**: 29 locais, 21 de leitura (4 `fetch` e 17 `invoke --send=no` com `expect_json`) e 15 de escrita.

- **Nenhum comando incompleto, nenhuma ABI pendente, nenhum contrato bloqueado.**
- **Sem chamada fictícia ao Executor.** `prove_executor_wiring` (builtin offline) prova a fiação a partir de fatos já verificados no run:
  - o código on-chain é o artefato registrado;
  - o construtor `(gate: address)` declara `WrongWiring` #902;
  - a criação foi feita com `--gate` igual ao Gate registrado;
  - `Gate.config()` nomeia esse Executor e esse Token.
- Leituras antes do bootstrap: `config`, `compliance`, `identity_verifier`, `issuer`, `decimals`, `name`, `symbol` e `admin`.
- Leituras finais: `balance`, `total_supply`, `allowance`, `is_eligible` ×3, `state` ×2 e `ctx`.
- O token não exporta a validade da allowance. `live_until_ledger` é parâmetro do run e não há getter inventado.
- **Bloqueios restantes (todos externos):**

  | Bloqueio | O que trava |
  | --- | --- |
  | R-04, E-01 | os uploads |
  | I-01 | rebuild e uploads |
  | I-02 | `issue` |
  | P2-ONLINE | `approve` e `issue` |
  | P2-IDENTITIES | os 8 endereços |

- **Bootstrap local da demonstração:** um titular, MDA com 0 decimais, supply 1000, allowance 400 e mandatos de 200. O supply é verificado por `check_total_supply` (= 1000). As jornadas Wasm da TASK-004 registram supply 1500 porque o harness tem um segundo titular (§7 do parecer), e o plano desta demonstração omite essa segunda emissão.

## 3. Salts e isolamento

- O salt é o SHA-256 de `mandate:testnet:<namespace>:<componente>`, a convenção da TASK-004. Com `v1`, os salts são idênticos aos publicados.
- **Instâncias independentes por cenário (decidido):** cada conjunto usa namespace e `run_id` próprios (por exemplo `v1-scn-b`). Isso atende à recomendação do revisor (isolamento por run) sem abandonar a convenção publicada.
- O manifesto registra o namespace, o salt efetivo e o rótulo de cada papel, que não podem mudar na retomada.
- O feed recusa:
  - um run real que sirva dois cenários;
  - dois deployments com o mesmo namespace.
- **Cenário A é só local (decidido):** `profile: "local_only"` na especificação. A evidência de rede de A é recusada pelo construtor e pelo validador do feed.

## 4. Operação: confirmação terminal e reconciliação por tentativa (§5, condições 1–3)

- **O código de saída não é fato.** Uma escrita só fica `succeeded` com `getTransaction` igual a `SUCCESS` para o **hash da tentativa corrente**.
  - `FAILED` vira `failed_onchain` (exit 11).
  - Sem hash, `NOT_FOUND`, resposta divergente ou malformada, ou erro de transporte viram `unknown` e exigem reconciliação.
  - A consulta é limitada, e a resposta é sanitizada, canonicalizada e guardada como `<sha256>.json` (0600) no diretório privado do run.
- **Sem acesso implícito à rede:** o pipeline não tem confirmador por padrão. A CLI só liga `getTransaction` com `--execute`, e as travas impedem escrita nesta fase. A suíte desativa `urlopen` globalmente, então nenhum teste alcança RPC.
- **Reconciliação ligada à tentativa:**
  - `succeeded` e `failed_onchain` exigem `--terminal-response FILE` com o status certo, e o hash precisa ser o impresso pela CLI **nessa** tentativa;
  - `not_submitted` com `never_signed` só vale sem hash impresso;
  - `tx_expired_not_found` exige `NOT_FOUND`, com `latestLedger` maior que `valid_until_ledger`;
  - a resolução persiste a tentativa, o digest da resposta, `checked_ledger` e `valid_until_ledger`.
- **Git atualizado imediatamente antes de cada escrita** (D-09), além das demais travas.

## 5. Publicação (§8, condição 4, TASK-010)

- **Fatos contra o modelo:** `validate_feed(spec=…)` compara cada fato da especificação repetido no feed: parâmetros, títulos, perfil, `expected_final` e, por passo, operação, ator, valor, destino, mandato, sequência, ordem, expectativa e `after`. A reprodução do revisor (C.1 com `amount` 51) agora é recusada.
- **Projeção pública** (`mt7 feed publish`):
  - só entram `transaction_succeeded` e `transaction_failed`;
  - cada confirmação é verificada contra a resposta terminal guardada (digest, status, ledger e hash);
  - o mapa de erros versionado é obrigatório;
  - resumo, cobertura e estado são recalculados depois da seleção;
  - o vínculo com a pré-assinatura vira `null`, ou seja, "não demonstrado".
- **Digest:** cada publicação grava um `.sha256` ao lado, verificado por `feed validate --public --digest`.
- **Compromissos do deployment publicado:** manifesto validado com plano e versão (sha), rede, `run_id`, commit limpo (real) e bytes instalados iguais aos esperados do conjunto.
- **Feed público vazio** commitado em `infra/testnet/public/feed.v1.json` com o `.sha256` correspondente. Não há evidência real.
- **Exemplos sintéticos:** `feed.fixture.json`, `feed.public.fixture.json` e três respostas `getTransaction` sintéticas em `examples/responses/`.

## 6. Preflight (§4.1, §11)

- São **seis indicadores**. Os quatro primeiros são encadeados; `deployment_confirmed` depende só de `configuration_validated` e do manifesto, independentemente da autorização corrente. O novo `demonstration_ready` exige `deployment_confirmed` mais os passos de bootstrap e de leitura final. A expressão "cinco níveis cumulativos" foi corrigida na documentação.
- `deployment_authorized` confere a existência do arquivo de **cada alias** planejado no repositório privado de identidades, sem ler nenhum. Um plano de identidades ilegível bloqueia, e esse caso foi encontrado e corrigido nesta fase.
- **Critérios do `--online`** (implementados e não executados):
  - saúde;
  - passphrase exata;
  - `protocolVersion` presente e maior ou igual ao protocolo de interface dos contratos (28, lido dos binários);
  - sequência positiva;
  - concordância entre `getNetwork` e `getLatestLedger`.
- Estado no worktree real:

  | Nível | Estado |
  | --- | --- |
  | `infrastructure_prepared` | sim |
  | `contracts_built` | **sim** (conjunto `task-004` integrado e verificado) |
  | `configuration_validated` | não (crates I-01 e plano bloqueado) |
  | `deployment_authorized` | não |
  | `deployment_confirmed` | não |
  | `demonstration_ready` | não |

## 7. Compatibilidade com a futura TASK-005 (sem ABI nem hashes inventados)

- Um novo pacote de contratos entra como **outro conjunto**: `mt7 artifacts import-set --set-id task-005 --source DIR --expected LISTA …`. A importação só aceita bytes que batam com a lista publicada, e extrai e versiona a ABI dos próprios binários.
- `mt7 abi diff <ref.json> <novo.wasm>` lista exatamente o que mudou: funções, tipos, erros e eventos (por exemplo, os eventos E-01).
- Trocar `artifact_set` no gerador do plano atualiza caminhos e hashes esperados. Os argumentos de construtor continuam conferidos contra a nova ABI por `check_interfaces` e `check_abi_offline`.
- Um ensaio de importação com id `task-005` (bytes da TASK-004, só em teste) prova o caminho. Nenhum arquivo `task-005` foi criado no repositório.

## 8. Verificações

| Verificação | Resultado |
| --- | --- |
| Suíte (Python 3.14.2) | **264 testes OK**, sem skip |
| Suíte (Python 3.9.6) | **264 testes OK**, sem skip |
| Cópia limpa isolada (`env -i`, HOME/TMPDIR vazios) | 264/264 nas duas versões, sem skip, HOME vazio ao final (§9) |
| Mutações | **24/24 detectadas**: 10 da R1 (uma atualizada para o novo reconcile) e 14 novas (módulo malformado, ABI, hash esperado, `NOT_FOUND` aceito, vínculo à tentativa, fatos da especificação, classes na projeção, digest das confirmações, prova do Executor, Git antes da escrita, bytes instalados, perfil local, aliases, protocolo online) |
| `mt7 artifacts check-set --set-id task-004` | bytes, módulo, ABI, construtores, protocolo e metadados verificados |
| `mt7 schema check`, `mt7 scenarios check` | ok; 7 cenários |
| Ensaio do plano commitado (teste, CLI falsa) | 9 verificações de artefato e ABI passam; para em `rebuild_wasm` (I-01); só comandos locais |
| `mt7 feed publish` | feed vazio, `projection=public_confirmed`, digest conferido |

## 9. Snapshot de saída e reprodução

Os valores finais estão no relatório entregue no chat, porque mudam a cada edição. Reprodução:

```sh
find scripts/testnet infra/testnet tests/testnet docs -type f | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256
R="$(dirname "$(rustup which rustc)")"; T="$(mktemp -d)"; mkdir "$T/h" "$T/t"
env -i HOME="$T/h" TMPDIR="$T/t" PATH="$R:/opt/homebrew/bin:/usr/bin:/bin" tests/testnet/run.sh -v
env -i HOME="$T/h" TMPDIR="$T/t" PATH="$R:/usr/bin:/bin:/opt/homebrew/bin" tests/testnet/run.sh -v
scripts/testnet/mt7 artifacts check-set --set-id task-004
scripts/testnet/mt7 feed validate --public --digest infra/testnet/public/feed.v1.json
```

Atenção: `deploy run` chama `stellar contract info` (local) e cria `<private>/cli-home`. Em ensaio, use `MT7_PRIVATE_DIR` temporário (runbook §2).

## 10. Pendências e portão de revisão

- **Externas:**
  - R-04 (revisão da TASK-004);
  - E-01 (eventos do Gate, que mudariam o hash, e então entraria um novo conjunto);
  - I-01 (fontes para o rebuild);
  - I-02 (assinatura não-source pela CLI);
  - I-03, só como verificação na primeira simulação: codificação JSON do struct, snake_case e forma de retorno;
  - P2-ONLINE, P2-IDENTITIES;
  - A-05 (contas G);
  - A-07 (baseline; A segue local);
  - C-01 (destino do feed).
- **Portão (§10.7):** zero skip, schema consistente, nenhum comando incompleto e nenhuma ABI pendente nos passos pretendidos, nenhuma escrita habilitada. Todos estão atendidos. O próximo passo exige **decisão separada** para o preflight online, somente leitura.
