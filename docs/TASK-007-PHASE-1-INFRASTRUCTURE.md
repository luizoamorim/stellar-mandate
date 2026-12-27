# TASK-007 · Fase 1 · Arquitetura da infraestrutura de Testnet (revisão R1)

Estado: preparação offline, remediada após a revisão independente do Codex B (`PASS_OFFLINE_WITH_CONDITIONS`). Nenhum deploy, transação, funding, identidade ou chave foi criado. Nada foi commitado.

Documentos relacionados:

- [TASK-007-RUNBOOK.md](TASK-007-RUNBOOK.md): procedimentos reproduzíveis para Mac e Linux.
- [TASK-007-SCENARIOS.md](TASK-007-SCENARIOS.md): cenários A a G.
- [TASK-007-EVIDENCE.md](TASK-007-EVIDENCE.md): classes de evidência e regras.
- [TASK-007-FEED-INTEGRATION.md](TASK-007-FEED-INTEGRATION.md): contrato do feed para o Claude C (TASK-010).
- [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md): as 27 pendências A/C/D com estado atualizado.
- [TASK-007-R1-REMEDIATION.md](TASK-007-R1-REMEDIATION.md): relatório da remediação.

## 1. Princípios

1. **Nenhuma ABI inventada.** O que depende dos contratos é dado do plano (`infra/testnet/deploy-plan.json`) e fica `blocked_by` com um identificador rastreável. Só o construtor do Executor (`__constructor(gate)`) entrou no plano, porque foi decidido pelo coordenador. Mesmo ele é conferido contra a interface compilada antes de qualquer passo de rede.
2. **Prontidão e autorização são coisas diferentes.** O preflight reporta seis indicadores: os quatro primeiros são encadeados, `deployment_confirmed` independe da autorização corrente e `demonstration_ready` exige o bootstrap. Nenhum deles autoriza escrita sozinho (§3).
3. **A escrita em rede passa por oito travas, reavaliadas antes de cada escrita**, inclusive na retomada (§5).
4. **Nada sensível dentro do repositório**, nem mesmo ignorado pelo Git. Configuração privada, identidades, estado e logs ficam em `$HOME/.config/stellar-mandate/testnet/` (§4).
5. **Cada evidência diz exatamente o que provou.** São sete classes que nunca se misturam e um feed cujos campos derivados são recalculados pelo validador ([TASK-007-EVIDENCE.md](TASK-007-EVIDENCE.md)).
6. **Poucas dependências:** `python3 >= 3.9` (biblioteca padrão), `bash`, `git` e as ferramentas Rust/Stellar de referência.

## 2. Layout

```
scripts/testnet/
  mt7                         wrapper bash (bash 3.2+): python3 -I -B, sem .pyc
  mandate_testnet/
    config.py                 config pública + diretório privado externo + validação
    stellar_cli.py            invocação isolada e CLASSIFICAÇÃO verificável dos comandos
    proc.py                   subprocess sem shell; toda falha vira CommandFailed
    preflight.py              seis indicadores de prontidão, somente leitura
    rpc.py                    cliente JSON-RPC read-only (allow-list de métodos)
    artifacts.py              registro/verificação SHA-256 de WASM
    strkey.py                 SEP-23 + derivação offline de contract ID
    manifest.py               manifesto, escrita atômica, locks, histórico de tentativas
    pipeline.py               plano, WriteGuard, retomada, reconciliação
    scenarios.py              modelo de referência A–G (vetores completos)
    evidence.py               evidências, correspondência com o cenário, feed v1
    schemas.py                gera os JSON Schemas a partir das constantes do código
    jsonschema_lite.py        validador JSON Schema mínimo (stdlib)
    sanitize.py               redação de segredos e dados pessoais
    cli.py                    subcomandos
infra/testnet/
  network.testnet.json        config pública (sem credenciais, sem caminhos privados)
  env.testnet.example         modelo do arquivo PRIVADO <private>/env
  toolchain.json              versões de referência
  identities.json             plano de identidades (sem chaves)
  deploy-plan.json            41 passos (R1: travado/bloqueado)
  scenarios.v1.json           especificação dos cenários
  schema/*.schema.json        JSON Schemas gerados (evidence, feed, manifest)
  examples/*.json             exemplos SINTÉTICOS (FIXTURE-) + feed vazio + feed sintético
tests/testnet/                210 testes offline + gerador dos exemplos (fixtures_gen.py)
```

## 3. Níveis de prontidão (P0-01)

| Nível | Exige | Estado atual |
| --- | --- | --- |
| `infrastructure_prepared` | ferramentas, lockfile, config de rede, isolamento; nenhuma `fail` | **sim** |
| `contracts_built` | o anterior, mais quatro papéis cujos artefatos (conjunto `task-004`) são módulos Soroban bem formados, com hash esperado, ABI integral da referência, protocolo e metadados de toolchain; arquivos e bytes distintos por papel | **sim** (Fase 2) |
| `configuration_validated` | o anterior, mais plano completo (sem passo bloqueado, comando incompleto ou marcador PENDING; ABI de construtor decidida), toolchain idêntico à referência (sem *drift*) e fontes dos quatro crates `cdylib` presentes (rebuild) | não (I-01, plano bloqueado) |
| `deployment_authorized` | o anterior, mais plano destravado, `MT7_ALLOW_NETWORK_WRITES=testnet` no processo, RPC revisado, árvore limpa e o arquivo de **cada** alias planejado no repositório privado de identidades | não |
| `deployment_confirmed` | `configuration_validated` e um manifesto (`--run-id`) consistente, com todos os passos de upload, deploy e verificação em `succeeded`; **não** depende da autorização corrente | não (sem run) |
| `demonstration_ready` | `deployment_confirmed` mais os passos de bootstrap e de leitura final em `succeeded` | não |

Os quatro primeiros são encadeados. A versão anterior deste documento falava em "cinco níveis cumulativos", o que estava impreciso (correção pedida no parecer R1 §4.1).

`--require NÍVEL` sai com código 4 se o nível não for atingido. `--require-deploy-ready` equivale a `--require deployment_authorized`. O indicador ambíguo `deployment_ready` deixou de existir. Mesmo `deployment_authorized` não substitui `--execute` nem as travas do pipeline.

## 4. Configuração privada fora do repositório (P0-03)

```
$HOME/.config/stellar-mandate/testnet/      0700, dono = usuário atual
  stellar/     config dir isolado da CLI (identidades, só quando autorizado)
  env          overrides MT7_* (0600): MT7_RPC_URL, MT7_RPC_EXTRA_ALLOWED_HOSTS, MT7_RPC_HEADER
  state/       runs/<run-id>/: manifesto (0600), logs sanitizados, WASM, specs, bytes buscados
  cli-home/    HOME dedicado dos processos da CLI Stellar
```

- **Localização:** vem de `private_dir` (`$HOME/...`) ou da variável de processo `MT7_PRIVATE_DIR`. O caminho real é resolvido, com symlinks.
- **O que é recusado:**
  - caminho relativo;
  - dentro do repositório, ou contendo o repositório;
  - dentro de qualquer árvore Git, inclusive outros worktrees;
  - sobreposição com a configuração global da CLI (`~/.config/stellar`, `~/.stellar`, `XDG_CONFIG_HOME/stellar` e equivalentes);
  - diretórios que não sejam 0700, arquivos que não sejam 0600, dono diferente do usuário e symlinks.
- **Criação:** `load_network_config` e o preflight **nunca** criam o diretório. Ele só é criado com 0700 quando um comando precisa gravar estado (`ensure_private_dir`).
- **O arquivo nunca destrava escrita:** `MT7_ALLOW_NETWORK_WRITES` e `MT7_PRIVATE_DIR` só são aceitos do ambiente do processo. No arquivo `env`, causam erro de configuração.
- **Legado:** se `infra/testnet/.stellar` ou `infra/testnet/.env.testnet` existirem, o preflight falha. As chaves `stellar_config_dir` e `state_dir` não são mais aceitas na config pública.
- **Estado:** um `--state-dir` explícito também precisa estar fora do repositório.
- **Visão pública:** `public_view()` mostra o diretório privado como `<private>`, e o manifesto troca o caminho privado por `<private>` e o diretório do run por `<run_dir>`.
- **RPC não revisado:** um host aceito só por `MT7_RPC_EXTRA_ALLOWED_HOSTS` fica marcado como não revisado. Escrita e evidência pública são recusadas enquanto ele estiver em uso.

## 5. Pipeline de deployment

### 5.1 Classificação verificável dos comandos (P0-02)

`stellar_cli.classify` deriva o efeito do argv. A declaração `network` do plano precisa ser igual ao efeito derivado: um passo `read` nunca pode submeter.

| Comando | Efeito |
| --- | --- |
| `contract build`, `keys public-key`, `contract info … --wasm` | local |
| `contract fetch`, `contract read`, `contract info … --contract-id/--wasm-hash`, `tx simulate/fetch`, `ledger latest`, `events` | leitura |
| `contract invoke … --send=no` | leitura (simulação, nunca assinada nem enviada) |
| `contract invoke` sem `--send=no`, `--send=default` | escrita |
| `contract upload/deploy/extend/restore`, `tx send`, `keys fund` | escrita |
| Comando desconhecido; `--send=yes`, `--build-only`, `--is-view`, `--sign-with-lab`, `--pull`, `--docker-host`; `keys secret/use`, `network use`, `env` | recusado |

O plano só é aceito se cumprir quatro regras:

- comando incompleto (por exemplo, `invoke` sem `--id` ou sem função) só pode existir em passo `blocked_by`;
- um placeholder `{out:PASSO.chave}` exige dependência declarada, direta ou transitiva, desse passo;
- `{artifact:…}` exige dependência de `register_artifacts`;
- builtins são sempre offline.

O efeito é verificado de novo sobre o argv já resolvido, antes da execução.

### 5.2 Ordem de inicialização decidida (P1-02)

> **Atualizado após a TASK-004.** O plano agora tem 62 passos, com os argumentos reais dos construtores, os salts por rótulo `mandate:testnet:v1:<componente>`, os hashes esperados e as leituras com valor esperado. Ver [TASK-007-TASK-004-INTEGRATION.md](TASK-007-TASK-004-INTEGRATION.md). O diagrama abaixo é o da R1.

```
build_wasm ─► register ─► verify ─► inspect_<papel>×4 ─► check_interfaces
derive_contract_ids (só o endereço PÚBLICO do deployer) ─► confirm_deployer (identidade isolada == endereço previsto)
upload ×4 ─┐
           ├─► deploy_demo_identity ─► record ─► fetch ─► compare
           ├─► deploy_mandate_gate   (recebe Executor/Token PREVISTOS) ─► record ─► fetch ─► compare
           ├─► deploy_executor       (__constructor(gate) = Gate real; WrongWiring) ─► record ─► fetch ─► compare
           └─► deploy_rwa_token      ─► record ─► fetch ─► compare
verify_wiring_gate / _executor / _token   (leitura, --send=no)
set_eligible_holder / _atlas_fund / _vega_fund ─► mint_initial_balance ─► approve_shared_allowance
issue_mandate_m01 ─► issue_mandate_m02 ─► post_deploy_state_check (leitura, --send=no)
```

- **Verificação antes do bootstrap:** os bytes de cada contrato são comparados logo após sua criação, antes da criação do próximo, e os vínculos cruzados são lidos antes de qualquer configuração ou emissão.
- **Executor:** depende explicitamente de `record_mandate_gate` e `compare_mandate_gate`. O argumento `--gate` vem de `{out:record_mandate_gate.contract_id}`, que o pipeline já conferiu contra o ID previsto.
- **WrongWiring:** se o Gate não guardar o endereço deste Executor, o construtor falha. Como a CLI simula antes de enviar, essa falha aparece antes da submissão. Se o resultado ficar incerto, vale a reconciliação (§5.4).
- **Sem setter:** o passo `configure_executor_approval` foi removido, porque o Gate fixa o Executor no construtor.
- **Transações separadas, passos separados:** a elegibilidade tem três passos (holder, Atlas e Vega) e há dois `issue`. O titular entrou na elegibilidade porque o RWA valida a origem e o destino.
- **Uma escrita por vez:** um lock por diretório de estado (`.writes.lock`) impede dois runs de escrever ao mesmo tempo.

### 5.3 Travas de escrita (`WriteGuard`, reavaliadas antes de cada escrita)

1. `network_writes_allowed=true` no plano (mudança revisada);
2. `--execute`;
3. `MT7_ALLOW_NETWORK_WRITES=testnet` no ambiente do processo;
4. Testnet com RPC na allow-list commitada;
5. árvore limpa e mesmo commit que iniciou o run;
6. plano completo;
7. deployer confirmado (`confirm_deployer`);
8. artefatos re-hasheados e manifesto consistente.

### 5.4 Manifesto, retomada e reconciliação

| Estado | Passo offline/leitura | Passo de escrita |
| --- | --- | --- |
| `succeeded` | pula; na retomada, as expectativas são reaplicadas às saídas gravadas | idem |
| `running` (interrompido) | volta a `pending` | vira `unknown` e exige reconciliação (exit 7) |
| `failed` | só com `--retry-failed` | só quando o binário nem iniciou (126/127) |
| `unknown` | — | `mt7 deploy reconcile` |
| `failed_onchain` | — | terminal: confirmado em ledger com falha; novo envio só com `--retry-failed` |
| `blocked` | para (exit 4) | para (exit 4) |

Reconciliação (`--outcome`):

- **`succeeded`:** exige `tx_hash` e `ledger` da resposta terminal de `getTransaction`, todas as saídas obrigatórias e todas as expectativas originais do passo (por exemplo, o ID implantado igual ao previsto). O hash precisa coincidir com o que a CLI imprimiu, se ela imprimiu algum.
- **`failed_onchain`:** exige `tx_hash` e `ledger`.
- **`not_submitted`:** (texto da R1, superado) exigia `--basis never_signed` ou `--basis tx_expired_not_found`. Desde a Fase 2 R1 só `tx_expired_not_found` com janela gravada antes do envio (I-04); ver RUNBOOK §4. Ausência momentânea no explorer não prova que nada foi enviado.

Cada tentativa fica em `attempts_log` com início, fim, código de saída, hash impresso pela CLI e resolução.

A retomada confere, além do que já conferia na fase 1:

- `run_id` igual ao do diretório;
- papéis do manifesto contidos nos papéis do plano;
- modo de rede, tipo e dependências de cada passo iguais aos do plano;
- endereço do deployer igual ao que iniciou o run;
- hash do binário `stellar` igual ao registrado no início.

`--allow-commit-change` é recusado assim que alguma escrita tiver começado. O manifesto é gravado com 0600, `fsync` do arquivo e do diretório.

## 6. Ciclo Gate ↔ Executor (D-01, decidido)

São endereços pré-calculados, sem setter. O salt é o SHA-256 de `"mandate:testnet:<namespace>:<componente>"` em UTF-8, convenção da TASK-004. Desde a Fase 2 R2 o namespace padrão é o do plano (`v2`), `v1` é reservado e a resolução é única (`pipeline.resolve_namespace`). Planos sem `salt_scheme`, usados só nos testes, mantêm `"mt7|<run_id>|<papel>"`. e o ID é a derivação `HashIdPreimage::ContractId` pela conta do deployer. O resultado é idêntico ao de `stellar contract id wasm` da CLI 28.1.0, com vetor fixo e teste cruzado.

O desenho é **assimétrico**:

- só o Gate recebe um endereço que ainda não existe (o do Executor previsto) e não pode chamá-lo;
- o Executor recebe o Gate real e verifica o vínculo (WrongWiring).

`mt7 deploy predict --run-id R --deployer-address G...` mostra os quatro salts e IDs offline. Para isso basta o endereço público.

## 7. Identidades

O plano está em `infra/testnet/identities.json`. Nenhuma chave foi gerada. Quando autorizado, cada alias `mt7-*` será criado em `<private>/stellar`, sem `--secure-store`.

| Papel | Funding | Motivo |
| --- | --- | --- |
| Deployer, Issuer, Holder | obrigatório | pagam taxas ou autorizam como contas clássicas |
| Nova, Ember | obrigatório* | autorização do agente (*hipótese condicionada a A-05/D-03) |
| Atlas Fund, Vega Fund | não | só recebem |

## 8. O que não foi feito (restrição da fase)

- Nenhuma chamada de rede; `--online` não foi executado.
- Nenhuma chave, identidade, conta, funding, deploy ou transação.
- Nenhum arquivo foi alterado fora de `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`.
- Nenhum commit.
