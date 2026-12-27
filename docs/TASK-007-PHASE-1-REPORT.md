# TASK-007 · Fase 1 · Relatório final

> **Registro histórico.** A remediação R1, feita após a revisão do Codex B, substitui as partes deste relatório sobre preflight, credenciais, plano de deploy (agora com 41 passos), evidências, feed e contagem de testes (agora 210). Ver [TASK-007-R1-REMEDIATION.md](TASK-007-R1-REMEDIATION.md).

Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`. Nada foi commitado.

## Arquitetura

O `mt7` (`scripts/testnet/mt7`) é um wrapper bash para um pacote Python que usa só a biblioteca padrão (`scripts/testnet/mandate_testnet/`). Os dados públicos ficam em `infra/testnet/`, e o estado de execução fica em diretórios git-ignored. O detalhamento está em [TASK-007-PHASE-1-INFRASTRUCTURE.md](TASK-007-PHASE-1-INFRASTRUCTURE.md).

- **Preflight** somente leitura: toolchain, target, CLI, `Cargo.lock`, git, higiene de ambiente, rede, isolamento e artefatos. O `--online` (read-only) é opcional.
- **Rede isolada:**
  - só Testnet, com passphrase exata;
  - RPC https em allow-list;
  - credenciais apenas no `.env.testnet` git-ignored;
  - a CLI recebe ambiente limpo, `--config-dir` próprio e flags de rede explícitas.
- **Pipeline** definido como dados: 31 passos com build, SHA-256, upload, deploy, registro, configuração, fetch e comparação. Tem manifesto atômico, lock, retomada, reconciliação de escritas incertas e tripla trava de escrita.
- **Gate ↔ Executor:** recomendação de IDs determinísticos. A derivação offline é idêntica à da CLI 28.1.0.
- **Cenários A–G:** especificação JSON verificada contra o modelo de referência. Controle: 800/200; revogado: 850/250.
- **Evidências v1:** cinco classes exclusivas, regras cruzadas, sanitização e um feed v1 para o frontend.

## Arquivos criados

- `scripts/testnet/`: `mt7`, `mandate_testnet/{__init__,__main__,artifacts,cli,config,errors,evidence,manifest,pipeline,preflight,proc,rpc,sanitize,scenarios,stellar_cli,strkey}.py`
- `infra/testnet/`: `network.testnet.json`, `env.testnet.example`, `toolchain.json`, `identities.json`, `deploy-plan.json`, `scenarios.v1.json`
- `infra/testnet/schema/`: `evidence.v1.schema.json`, `feed.v1.schema.json`, `manifest.v1.schema.json`
- `infra/testnet/examples/`: quatro evidências **sintéticas** (`fixture=true`) e `feed.phase1.json` (sem evidência)
- `tests/testnet/`: `run.sh`, `_support.py`, `test_{config,strkey_cli,preflight,artifacts,pipeline,evidence,scenarios_feed,cli}.py`
- `docs/`: `TASK-007-PHASE-1-INFRASTRUCTURE.md`, `TASK-007-RUNBOOK.md`, `TASK-007-SCENARIOS.md`, `TASK-007-EVIDENCE.md`, `TASK-007-DEPENDENCIES.md` e este relatório

## Verificações executadas

| Verificação | Resultado |
| --- | --- |
| `mt7 preflight` (ambiente real) | `infrastructure_ready=true deployment_ready=false`: 13 pass, 1 warn (árvore suja pelos arquivos novos), 2 blocked (A-01), 0 fail |
| Versões locais | rustc/cargo 1.100.1, Stellar CLI 28.1.0 (stellar-xdr 28.0.0), `wasm32v1-none` instalado, Cargo.lock 28.0.0 / 28.0.2 / 0.8.0 |
| `mt7 deploy run` (state dir temporário) | exit 4 em `build_wasm` (A-01); manifesto consistente |
| `mt7 scenarios check` | 7 cenários consistentes |
| Derivação de contract ID | idêntica a `stellar contract id wasm` (offline, config dir temporário, RPC inalcançável) |
| `git check-ignore` | `.stellar/`, `.env.testnet` e `target/testnet` ignorados |
| Escopo | `git status`: apenas arquivos novos nas quatro áreas autorizadas; sem `__pycache__` e sem estado em `target/` |
| Mutação | desativar a trava de escrita, a limpeza de ambiente, a redação de seeds ou as regras de transação faz testes falharem |

## Testes offline

`tests/testnet/run.sh` executa **128 testes, todos OK**, em Python 3.14.2 e também no Python 3.9.6 do sistema macOS. Cobertura:

- configuração incompleta;
- rede incorreta (mainnet, futurenet, quase-Testnet, http, credenciais em URL, host fora da allow-list, explorer de mainnet);
- artefato ausente, inválido ou adulterado;
- manifesto inconsistente (plano, rede, commit e artefato alterados; manifesto truncado; dependência não concluída; ID inválido ou duplicado; divergência com o ID pré-calculado);
- retomada (interrupção em escrita leva a reconciliação; interrupção em leitura leva a reexecução; lock ativo ou órfão; nada é repetido após sucesso);
- sanitização (seeds, URLs, headers, mnemônicos, caminhos pessoais; idempotência);
- separação entre simulação e execução real, com as cinco classes e regras cruzadas;
- propagação de falhas (código de saída original, stderr sanitizado, binário ausente, exit codes através do wrapper).

## Bloqueios e pendências

- **Claude A:** A-01 a A-08 (crates e WASM, construtores, configuração, interface de mandato, tipo de conta, leituras, baseline, erros tipados).
- **Claude C:** C-01 a C-08 (entrega do feed, rótulos, decimais, selos de classe, mapeamento de motivos, versionamento, links, fronteira do adaptador).
- **Decisões:** D-01 a D-11. As principais são D-01 (ciclo), D-02 (rejeição on-chain), D-03 (submissor), D-05 (isolamento de cenários) e D-06 (onde versionar evidências).

Os detalhes estão em [TASK-007-DEPENDENCIES.md](TASK-007-DEPENDENCIES.md).

## Reprodução

```sh
scripts/testnet/mt7 preflight
scripts/testnet/mt7 deploy plan
scripts/testnet/mt7 scenarios show
tests/testnet/run.sh
tmp="$(mktemp -d)"; scripts/testnet/mt7 --state-dir "$tmp" deploy run --run-id ensaio; echo "exit=$?"; rm -rf "$tmp"
```

## Próxima fase (proposta)

1. Receber as interfaces do Claude A, preencher o `deploy-plan.json` (artefatos, construtores e invocações) e remover os `blocked_by` correspondentes. É uma mudança revisada.
2. Rodar `preflight --online --require-deploy-ready`, que é read-only, e registrar a versão do protocolo.
3. Criar as identidades no config dir isolado e fazer o funding apenas das cinco obrigatórias, depois de confirmar a questão da conta existente (A-05).
4. Destravar as escritas (PR com `network_writes_allowed=true` mais a trava de ambiente) e fazer o deploy com retomada.
5. Implementar o coletor de evidências a partir de `getTransaction` e das leituras de contrato (A-06), executar os cenários A–G, sanitizar, validar e gerar o feed.
6. Fechar as travas novamente e entregar o feed ao Claude C.
