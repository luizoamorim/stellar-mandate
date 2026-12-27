# TASK-007 · Dependências e decisões (atualizado na R1)

Os identificadores abaixo aparecem em `infra/testnet/deploy-plan.json` (`blocked_by`), `identities.json` e `scenarios.v1.json`. Há ainda um bloqueio operacional, `P2-IDENTITIES`: as identidades só são criadas quando houver autorização.

Legenda de estado:

- **Decidido:** confirmado pelo coordenador.
- **Recomendado:** adotado como padrão técnico, com a recomendação do Codex B. Ainda depende de confirmação e não autoriza operação.
- **Pendente:** depende de outro agente ou de decisão.

Fontes: decisões do coordenador na abertura da R1; revisão independente do Codex B (`TASK-007-INDEPENDENT-REVIEW.md`, seção 8); plano da TASK-004 (Codex B). O plano da TASK-004 é proposta, não ABI definitiva.

Resumo (após a TASK-004): 27 itens. São **5 decididos** (D-01, D-03, D-08, D-10 e A-02, agora entregue), **5 entregues pela TASK-004 em revisão** (A-01, A-03, A-04, A-06 parcial, A-08), **14 recomendados** e **3 pendentes** (A-05, A-07, C-01). A integração acrescentou 6 bloqueios (I-01, I-02, I-03, R-04, E-01 e P2-ONLINE), além do P2-IDENTITIES, que já existia.

## 0000. Remediação I-04 (27/12/2026, branch `fix/task-007-i04-recovery`) · prevalece sobre §000 para I-04

Somente I-04 mudou; o restante de §000 vale como está. Detalhes em [TASK-007-I04-RECOVERY.md](TASK-007-I04-RECOVERY.md).

| ID | Estado | O que a remediação fez | O que ainda depende de quem |
| --- | --- | --- | --- |
| I-04 | Aberto, **ainda bloqueio explícito dos uploads**; pendência do Codex B corrigida offline, aguardando revisão | Reconhecimento vinculado à tentativa (run, passo, tentativa, início, hash; `binding: attempt/v1`); uma tentativa nova do mesmo passo nunca herda reconhecimento, e um `RUN_ID` repetido não a cobre (exige token da tentativa); entradas antigas (run, passo) não cobrem nada; avaliação na criação, na retomada **e antes de cada escrita**. Marcador durável `submission` (`not_started` → `started` antes de iniciar a CLI): interrupção antes dele é comprovadamente inofensiva e repetida, depois dele é incerta. `deploy abandon` (o run nunca mais retoma nem escreve, sem resolver nada) e `deploy uncertain` (tokens). Schema aceita a observação `NOT_FOUND` de uma tentativa `unknown` | **Codex B:** revisar. **Coordenação:** decidir se I-04 sai de `blocked_by` dos uploads. **I-04-W (rede):** caminho de submissão que grave a janela de validade antes do envio; sem ele, `not_submitted` continua inalcançável e uma tentativa sem hash ou sem resposta terminal só sai por abandono e novo namespace |

## 000. Estado após a Fase 2 R3 (26/12/2026) · prevalece sobre §00 e as tabelas abaixo

A R3 alterou somente F-03 (F-03-R2), I-04 (limite de `running` interrompido) e a referência histórica ao R-04 no comentário do plano e do mapa de erros. O restante da tabela é o estado da R2, preservado. Detalhes em [TASK-007-PHASE-2-R3-REPORT.md](TASK-007-PHASE-2-R3-REPORT.md).

Decisões da coordenação na R2: contratos v2 aprovados para integração local, eventos com esquema v1, feed `mandate.testnet.feed/v1`, namespace padrão `v2`, design do frontend congelado, C-01 aprovado e escritas de rede bloqueadas.

| ID | Estado | O que a R2 fez | O que ainda depende de quem |
| --- | --- | --- | --- |
| N-01 | **Fechado** | Regra única `pipeline.resolve_namespace` em previsão, criação, derivação e retomada. Padrão do plano `v2`, sem `v1` implícito, `v1` reservado (`salt_scheme.reserved_namespaces`). Run existente usa sempre o namespace gravado, e uma mudança explícita é recusada. Namespace já usado por outro run na mesma rede é recusado na criação e na previsão. Os 4 IDs previstos são iguais aos persistidos (testes de paridade) | — |
| R-04 | **Encerrado** | Codex A: TASK-004_FINAL `PASS` e V2_PACKAGE_FINAL `PASS`. Retirado dos uploads no plano (revisão `phase-2-r2-offline`). Na R3 o comentário do plano (revisão `phase-2-r3-offline`, mesmos 68 passos) e o do mapa de erros deixaram de citar a revisão como em andamento | TASK-005_R1 e TASK-006_LOCAL seguem `PASS_WITH_CONDITIONS` (F-01 logs da entrega, F-02 errata), a cargo de **Claude A**, sem efeito nos bytes |
| E-01 | **Decidido** | Pacote v2 (Gate `f7871d1a…`, eventos v1) no conjunto `task-005`, pin `SHA256SUMS 3cd365e5…` | — |
| I-01 | Aberto | Bytes verificados nos dois conjuntos | **Integração dos branches** (coordenação, fora desta rodada): workspace, crates, lock e toolchain para `rebuild_wasm` + `compare_rebuild` idênticos |
| I-02 | Aberto | Coerência do bootstrap verificada offline | **Rede + A-05:** dupla autorização de `issue` e agente com relayer, em ensaio autorizado |
| I-03 | Aberto, **agora bloqueio explícito dos 4 deploys** | ABI integral (formato 2); formato de eventos documentado; ingestão independe do formato do id | **Rede (simulação autorizada):** codificação JSON de structs e nomes nos construtores (`--cfg`) e invocações, forma dos retornos, forma de `getEvents` (`topicJson`/`valueJson`, i128, id/cursor) |
| I-04 | Aberto, **agora bloqueio explícito dos uploads** (primeiras escritas) | Tratamento conservador: sem resposta terminal o passo fica `unknown`, nunca é reenviado (nem com `--retry-failed`). A consulta `NOT_FOUND` fica vinculada ao hash. Um novo run na mesma rede é recusado enquanto outro tiver escrita `unknown`, salvo `--acknowledge-unknown` registrado no manifesto. O namespace do run abandonado continua ocupado. **R3:** uma escrita deixada `running` por um run sem lock vivo (processo morto no meio da escrita) conta como `unknown`; um run com lock vivo e escrita `running` é escrita em andamento, recusada sem possibilidade de reconhecimento; a avaliação dos outros runs também acontece na **retomada**, e cada reconhecimento fica gravado uma vez no manifesto do run que o fez. Limite: o lock de run é um arquivo com pid, válido só nesta máquina e neste diretório de estado; a relabelagem para `unknown` continua acontecendo ao retomar o run original | **Coordenação, antes da primeira escrita:** aprovar um caminho comprovado de recuperação (janela de validade gravada antes do envio) ou decidir explicitamente a política de indisponibilidade e abandono. **Abandonar um run não desfaz efeitos** |
| F-03 | **Fechado offline após F-03-R2 (R3)**; ingestão contínua não liberada | Store durável por (rede, Gate): página aplicada inteira ou nada, cursores opacos (só igualdade), geração esperada, reentrega da última página idempotente, ordem (ledger, chegada), rejeições persistidas e deduplicadas, conflito sem efeito, revalidação de todas as provas ao restaurar, escritor único, entrada operacional só com manifesto integralmente validado (plano, digest do plano, rede, run e digest do manifesto). **R3:** toda atualização, inclusive o reconhecimento de reentrega, acontece sob o lock e começa relendo o checkpoint persistido (existência, schema, rede, Gate, geração, cursor, digest do estado e digest dos bytes iguais à base da instância); base antiga é recusada sem gravar nada e invalida a instância. Falha **antes** da troca não avança disco nem memória; falha **depois** da troca invalida a instância. Instância invalidada só volta a ser usada após `reload()`, que revalida tudo | **Rede (I-03):** confirmar a forma real das páginas e do cursor. **Coordenação:** liberar a ingestão contínua só depois disso |
| C-01 | **Aprovado; produtor pronto** | Caminho `public/testnet/current.json` e `public/testnet/feeds/feed.v1.<sha256>.json` (relativos à raiz do site). Tamanho e SHA-256 sobre os bytes brutos antes do UTF-8; `generated_at`, `feed_kind` e `projection` exatos; ponteiro com campos fixos; escritor único (lock **ao lado** do diretório servido); troca atômica com fsync. Só uma projeção pública válida é entregue. Vetores compartilhados em `infra/testnet/examples/delivery/` (22 casos) | **Claude C:** leitor do ponteiro no frontend (critérios 1–5 do parecer Codex C), sem alterar o design. **Coordenação:** ativar `PUBLIC_DISPLAY` só após evidência real revisada. Nada foi criado em `web/` |
| C-05 | Corrigido na documentação | `ineligible` → `recipient_ineligible`; `issuer` é o ator | **Claude C:** alinhar o teste de tradução antes do leitor |
| A-05 | Aberto | — | **Coordenação:** contas G ou de contrato por papel |
| A-07 | Aberto, isolado | Cenário A `local_only` | **Contratos:** baseline A isolada, se desejada |
| P2-IDENTITIES, P2-ONLINE | Abertos | — | **Coordenação:** autorizar identidades; **rede:** ledger atual para prazos |

**Limitações que permanecem:**

- **Recuperação:** a CLI não grava a janela de validade, então `not_submitted` é inalcançável e uma escrita incerta depende de resposta terminal. O perfil estrito verifica a última tentativa e a unicidade dos vínculos, sem autenticar a fonte RPC nem reexecutar tentativas históricas.
- **Recarga do checkpoint:** depois de `StaleCheckpoint` ou de qualquer falha de armazenamento posterior à troca, o chamador precisa chamar `reload()` (ou abrir uma instância nova) e retomar do cursor persistido. A reentrega da última página é idempotente. O lock é consultivo (`flock`) e local: protege escritores que usam este código no mesmo sistema de arquivos, não cópias manuais do arquivo.
- **Indexação:** a forma JSON real de `getEvents`, do id e do cursor não foi observada (I-03). O cursor é tratado como opaco. Uma rejeição de evento do próprio Gate bloqueia a reconciliação até ser resolvida. Não há coordenação entre duas fontes RPC para a mesma (rede, Gate): um único escritor por store.
- **Entrega:** a troca atômica é local. Em hospedagem estática, o objeto imutável precisa estar disponível antes de o ponteiro ser divulgado, e caches podem servir o ponteiro anterior (critério do leitor: `no-store` no ponteiro).

Dependências de **rede** (exigem autorização específica; nenhuma executada): preflight somente leitura, P2-ONLINE, I-02, I-03, I-04 (prova da janela) e todo deployment. Dependências de **coordenação**: I-01, I-04 (política), A-05, P2-IDENTITIES, ativação pública, commit.

## 00. Estado após a Fase 2 R1 (25/12/2026) · prevalece sobre as tabelas abaixo

| ID | Estado | O que esta rodada fez | O que ainda depende de quem |
| --- | --- | --- | --- |
| R-04 | **Fechado com condições** | Codex A: TASK-004_R1 `PASS_WITH_CONDITIONS`, V2_PACKAGE_APPROVAL `PASS` (hashes do §5 do parecer = conjunto `task-005`) | **Coordenação:** autorizar a reexecução dos caminhos assinados (chaves Ed25519 efêmeras de teste) para o Codex A encerrar a condição; até lá os uploads seguem bloqueados por R-04 |
| E-01 | **Decidido** | Pacote v2 adotado (Gate `f7871d1a…`, eventos v1); conjunto `task-005` importado pelo formato oficial, pin `SHA256SUMS 3cd365e5…`; E-01 retirado do plano | Nada (uma futura v3 entraria como novo conjunto) |
| I-01 | Parcial | Bytes integrados e verificados (task-004 e task-005); `rust-toolchain.toml` e metadados conferidos nos binários | **Integração dos branches** (coordenação): trazer o workspace `contracts/`, `crates/` e o lock para este branch, para que `rebuild_wasm` + `compare_rebuild` provem rebuild idêntico |
| I-02 | Aberto | Plano exige dupla autorização em `issue` e relayer como pagador; coerência do bootstrap verificada offline | **Rede + decisão A-05:** provar, em ensaio autorizado, a assinatura de entradas não-source (titular + emissor; agente com relayer) pelo fluxo da CLI |
| I-03 | Parcial | ABI local integral (formato 2) e eventos; formato de eventos de entrada documentado | **Rede (simulação autorizada):** confirmar codificação JSON de structs (`--cfg`, `--m`), nomes snake_case, forma dos retornos, forma JSON de `getEvents` (`topicJson`/`valueJson`, i128) |
| I-04 | **Novo**, aberto | Remoção de `never_signed`; `not_submitted` só com janela de validade gravada **antes** do envio | **Infra + rede:** o caminho de submissão pela CLI não fixa nem expõe a validade da transação; enquanto não houver um caminho que a grave antes do envio, toda escrita incerta só se resolve por resposta terminal (`SUCCESS`/`FAILED`) ou abandonando o run (novo namespace) |
| A-05 | Aberto | — | **Coordenação:** escolher contas G ou de contrato por papel; validar carteira/assinatura correspondente (a TASK-004/005 só validou contas de contrato Ed25519) |
| A-07 | Aberto, isolado | Cenário A mantido `local_only` (construtor e validador recusam evidência de rede) | **Contratos:** fornecer um baseline A isolado, se a demonstração em rede de A for desejada |
| C-01 | **Proposta pronta** | Entrega atômica (`--deliver-dir`, ponteiro `current.json`, arquivo endereçado por digest) + `feed check-delivery`; regras em TASK-007-FEED-INTEGRATION §5 | **Claude C:** confirmar caminho servido, uso do ponteiro e verificação de digest no adaptador; **coordenação:** ativar `PUBLIC_DISPLAY` só após uma execução real revisada |

Dependências de **acesso à rede** (exigem autorização específica, nenhuma executada): preflight online somente leitura (`getHealth`, `getNetwork`, `getLatestLedger`), P2-ONLINE (ledger atual para `live_until_ledger` e `expires`), I-02, I-03, I-04 e todo deployment. Dependências de **intervenção da coordenação**: R-04 (autorização das chaves efêmeras de teste do Codex A), I-01 (integração dos branches), A-05, P2-IDENTITIES, ativação pública (C-01).

## 0. Estado após a Fase 2 (offline)

Fonte: parecer do Codex B sobre a R1 (§9) e a implementação da Fase 2 ([TASK-007-PHASE-2-REPORT.md](TASK-007-PHASE-2-REPORT.md)). As tabelas das seções 1 a 3 abaixo trazem o histórico. Esta tabela prevalece.

| ID | Estado | O que a Fase 2 fez / o que falta |
| --- | --- | --- |
| A-01 | **Integrado (candidato)** | Conjunto `task-004` com os 4 WASM no escopo, hashes publicados, ABI extraída dos binários e verificação integral. Falta: R-04, E-01 e as fontes para o rebuild (I-01) |
| A-02 | **Fechado no plano** | Argumentos `admin`, `cfg`, `gate` e os 6 do Token, conferidos por tipo contra a ABI; argv testado com CLI falsa |
| A-03 | Fechado em parte | MDA, 0 decimais, supply 1000, allowance 400, cap 200 e admin = emissor (lido por `admin()`). Falta a janela `live_until_ledger` e `expires` (P2-ONLINE) |
| A-04 | Fechado na ABI | `issue` com dupla autorização, `revoke`, tuplas `move`/`exec`. Falta a montagem de assinaturas não-source e o relayer (I-02) |
| A-05 | Aberto | Contas G ou contas de contrato por papel; a conta de contrato Ed25519 dos testes não valida carteiras externas |
| A-06 | **Fechado offline** | 17 leituras com valor esperado; Executor por prova formal (`prove_executor_wiring`), sem chamada fictícia; validade da allowance documentada como parâmetro (sem getter inventado) |
| A-07 | Aberto | Cenário A só local (`profile: local_only`) até haver baseline isolada |
| A-08 | **Fechado offline** | `error-map.v1.json` por contrato, obrigatório na publicação; colisão do código 1 (Gate WrongToken × Identity NotEligible) tratada pelo papel |
| C-01 | Aberto | Destino e entrega do `infra/testnet/public/feed.v1.json` (já com `.sha256`) |
| C-02 | Recomendação confirmada | Nova/M-01/1, Ember/M-02/2, Atlas, Vega; relayer distinto dos agentes |
| C-03 | Fechado | Strings para i128/u64; `amount_unit` = MDA, unidades inteiras |
| C-04 | Fechado offline | Sete selos internos; o público só tem confirmação terminal, ou feed vazio |
| C-05 | Fechado offline | Mapa A-08 ligado; `inconclusive` sem causa demonstrada |
| C-06 | Mantido v1 | Acréscimos opcionais (`projection`, `profile`, `salt_namespace`, `plan_sha256`, `last_corr`); mudanças incompatíveis vão para a v2 |
| C-07 | Fechado offline | URL canônica e vínculo do hash |
| C-08 | Fechado offline | Adaptador consome só o feed público validado (`--public --digest`, fatos contra o modelo) |
| D-01 | Fechado | Gate antes do Executor; convenção de salts versionada no manifesto (namespace, rótulo e salt efetivos) |
| D-02 | Condicional | D.4 em ledger só com autorização futura e confirmação terminal |
| D-03 | **Decidido** | Relayer separado; pagador distinto dos autorizadores. Execução depende de I-02 |
| D-04 | Mantido | Atlas e Vega sem funding |
| D-05 | **Decidido** | Instâncias independentes por cenário (namespace e run próprios), impostas pelo feed |
| D-06 | Fechado offline | Brutos, respostas e manifestos no diretório privado; publicação só da projeção confirmada |
| D-07 | Condicional | Critérios do `--online` implementados (protocolo ≥ 28, sequência, concordância); não executado |
| D-08 | Fechado offline | Credenciais externas; aliases conferidos por existência, sem leitura |
| D-09 | Fechado offline | Git atualizado antes de cada escrita; commit idêntico; árvore limpa para deployment real publicado |
| D-10 | Decidido, parcial | `rust-toolchain.toml` chega com I-01; metadados dos binários conferidos (rsver 1.100.1, cliver 28.1.0, sdk 28.0.0) |
| D-11 | Confirmado | Simulação, assinatura, submissão, incerteza e fatos terminais separados |

## 1. Claude A (contratos, TASK-004)

Atualizado em 24/12/2026 com a ABI implementada (`docs/TASK-004-CONTRACT-INTERFACES.md`, specs compilados). A TASK-004 está **em revisão independente** (R-04): "entregue" significa implementado e testado localmente pelo Claude A, ainda não revisado. Detalhes em [TASK-007-TASK-004-INTEGRATION.md](TASK-007-TASK-004-INTEGRATION.md).

| ID | Estado | Entrega da TASK-004 | Reflexo na TASK-007 | O que ainda falta |
| --- | --- | --- | --- | --- |
| A-01 | **Entregue** (em revisão) | Quatro crates `cdylib + rlib` (`demo-identity`, `mandate-gate`, `executor`, `rwa-token`); WASM em `evidence/task-004/wasm`; dois builds limpos idênticos | Pacotes, artefatos e hashes esperados no plano; `check_expected_artifacts`, `rebuild_wasm` e `compare_rebuild`; preflight compara os hashes | I-01 (integração neste branch), R-04, E-01 (eventos mudariam o hash do Gate) |
| A-02 | **Entregue** (em revisão) | `Identity(admin)`, `Gate(cfg: Config{issuer, token, executor})`, `Executor(gate)` com `WrongWiring` #902, `Token(issuer, compliance, identity, decimals, name, symbol)` | Os quatro deploys são comandos completos; `check_interfaces` confirmado com os WASM reais | I-03 (codificação JSON do struct na CLI) |
| A-03 | **Entregue** (em revisão) | `set_eligible` pelo admin; `mint` pelo emissor com `created`; `approve(owner, spender, amount, live_until_ledger)`; 0 decimais, MDA | `set_eligible` ×3, `mint`, `approve`; admin = emissor (convenção dos testes) | P2-ONLINE (`live_until_ledger`) |
| A-04 | **Entregue** (em revisão) | `issue(id, Mandate{principal, agent, payee, cap, expires})` com titular **e** emissor; `revoke(id)` pelo titular, terminal; tuplas `move` e `exec` | `issue_mandate_m01/m02` concretos; correspondência dos cenários (§6 da integração) | I-02 (dupla autorização pela CLI), P2-ONLINE (`expires`), E-01 (eventos) |
| A-05 | Pendente | Validadas só contas de contrato Ed25519 (AddressV2); contas G e carteiras não | Funding de Nova e Ember mantido como hipótese | Exercitar as autorizações com contas G (ou decidir por contas de contrato) |
| A-06 | **Entregue em parte** | Views de Gate, Token e Identity; o Executor não tem view | 15 leituras `--send=no` com `expect_json` | Leitura da instância do Executor (I-03); hoje a fiação é garantida pelo construtor e pelo hash |
| A-07 | Pendente | Não há baseline sem Gate | Cenário A sem implantação | Contrato ou configuração de baseline isolada |
| A-08 | **Entregue** (em revisão) | `GateError` 1–18, `ExecError` 901/902, `TokenError` 4001/4002, erros OpenZeppelin, `IdentityError` 1 | `infra/testnet/error-map.v1.json` (candidato), padrão em `evidence validate` e `feed build` | Confirmar no primeiro `transaction_failed` real que o código chega à raiz |

### Novos bloqueios de integração

| ID | Bloqueio |
| --- | --- |
| I-01 | TASK-004 ainda não integrada a este branch (workspace, `evidence/task-004/wasm`, `rust-toolchain.toml`) |
| I-02 | Assinatura de entradas não-source pela CLI (`issue` com duas autorizações; `execute` com o relayer como fonte) |
| I-03 | Codificações da CLI a confirmar na primeira simulação: struct JSON, nomes snake_case, retorno JSON, leitura da instância do Executor |
| R-04 | Revisão independente da TASK-004 (Codex A) |
| E-01 | Decisão sobre os eventos do Gate (`mandate_issued`, `mandate_revoked`, `mandate_executed`): muda o hash do Gate |
| P2-ONLINE | Parâmetros dependentes do ledger atual: `live_until_ledger`, `mandate_expires` |
| P2-IDENTITIES | Identidades isoladas, criadas só com autorização |

## 2. Claude C (frontend, TASK-010)

| ID | Estado | Ponto | Proposta |
| --- | --- | --- | --- |
| C-01 | Pendente | Entrega do feed | JSON estático validado, com versão, run, data e hash, copiado de forma atômica para o caminho indicado pelo Claude C. Hoje só o feed vazio é válido como "real" |
| C-02 | Recomendado | Papéis, rótulos e M-01/M-02 | Iguais ao simulador do navegador, com os IDs reais ligados no feed quando existirem |
| C-03 | Recomendado | Unidades e decimais | Strings decimais para valores; `expected_final` normalizado na R1; `decimals` pendente (A-03) |
| C-04 | Recomendado | Selos por classe, fixture, assinatura e envio | Tabela em [TASK-007-FEED-INTEGRATION.md](TASK-007-FEED-INTEGRATION.md) §3; nunca deduzir um fato de `expected_result` |
| C-05 | Recomendado | Mapeamento dos códigos do simulador | `revoked`→`mandate_revoked`, `scope`→`recipient_out_of_scope`, `cap`→`cap_exceeded`, `ineligible`→`recipient_ineligible` (`issuer` é o **ator** da suspensão/reabilitação, nunca um motivo nem sinônimo de revogação), só com causa observada; caso contrário, `inconclusive` |
| C-06 | Recomendado | Versão do schema | Feed e evidência v1 congelados na R1: só acréscimos opcionais; nova classe, resultado ou status gera v2 |
| C-07 | Recomendado (implementado) | Links | Só a URL canônica do explorer de Testnet, com id idêntico ao hash ou ID; validado na evidência e no feed |
| C-08 | Recomendado | Fronteira do adaptador | A TASK-010 consome só o feed validado e recusa versão desconhecida, inconsistência, fixture em produção e evidência sem vínculo |

## 3. Decisões

| ID | Estado | Decisão | Situação na R1 |
| --- | --- | --- | --- |
| D-01 | **Decidido** | Endereços pré-calculados, desenho assimétrico, sem setter | Implementado: `derive_contract_ids` com o endereço público, `deploy predict`, `expect` do ID em cada deploy e no reconcile |
| D-02 | Recomendado | Comprovação em ledger da rejeição D.4 | Alvo futuro, só com autorização específica; até lá, exibir apenas a classe observada |
| D-03 | **Decidido** | Quem paga e submete as transações dos agentes | Relayer descartável de Testnet (`mt7-relayer`, 8ª identidade, planejada e não criada); Nova e Ember só assinam a entrada `move`; o Executor continua spender e o Gate aplica o mandato. Execução depende de I-02 |
| D-04 | Recomendado | Financiar Atlas e Vega | Não, enquanto forem só destinatários (condicionado à ABI) |
| D-05 | Recomendado | Isolamento entre cenários | Instâncias próprias por cenário, com `run_id` novo e estado inicial comprovado; o feed exige um único run por cenário e marca `shared_run`; sem reset público |
| D-06 | Recomendado (implementado) | Onde ficam logs e evidências brutas | Fora da árvore, em `<private>/state`; só exportações sanitizadas e revisadas podem ser propostas para versionamento |
| D-07 | Recomendado | Provedor RPC | RPC público da SDF, sem segredo; host fora da lista commitada bloqueia escrita e evidência; a rede observada é validada antes do uso (`--online`, não executado) |
| D-08 | **Decidido** | Armazenamento das credenciais | `$HOME/.config/stellar-mandate/testnet/` (0700/0600, dono, fora de qualquer worktree); nenhuma credencial no repositório, nem ignorada; nenhuma criada |
| D-09 | Recomendado (implementado) | Árvore suja | Escrita e evidência real de rede exigem `git_dirty=false` e o mesmo commit, inclusive na retomada |
| D-10 | **Decidido** | Fixar Rust, target e CLI no repositório | A TASK-004 traz `rust-toolchain.toml` (1.100.1) e o `Cargo.lock` preservado; o preflight confere o pino quando o arquivo existir (chega com I-01) |
| D-11 | Recomendado | Interpretação dos trechos truncados | Item 2: configuração Testnet isolada com validação de passphrase. Item 6: simulação RPC. A R1 formalizou também envio reconhecido, envio incerto, recusa antes da inclusão e confirmação em ledger. Confirmar com o revisor |
