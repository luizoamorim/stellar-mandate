# TASK-007 · Fase 2 R2 · Remediação final da infraestrutura offline

Data: 26/12/2026. Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`, sem `git add`, commit, merge ou push.

Esta rodada responde a dois pareceres:

- Codex B, parecer final da Fase 2 R1 (interno, não distribuído; TASK-007_PHASE_2_R1 `PASS_OFFLINE_WITH_CONDITIONS`; V2_INTEGRATION_FINAL e EVENT_INGESTION_READINESS `BLOCKED`; INFRA_COMMIT_READINESS `HOLD`);
- Codex C, parecer final da TASK-009 R4 e da TASK-010 R1 (interno, não distribuído; C-01 e C-05).

Decisões da coordenação aplicadas: contratos v2 aprovados para integração local, eventos v1, feed `mandate.testnet.feed/v1`, namespace padrão `v2`, design do frontend congelado, C-01 aprovado e escritas bloqueadas.

**Entrada:** 117 arquivos, captura `f0bb34d0…`, idêntica à revisada pelo Codex B.

> **Errata da Fase 2 R3** (Codex B, parecer de commit da R2, interno, §§1, 4 e 7). Duas afirmações do §2 abaixo estavam erradas e foram corrigidas no próprio texto:
>
> - a falha de armazenamento **depois** da troca do arquivo (por exemplo no fsync do diretório) deixava o estado novo no disco e o antigo na memória, e a instância podia ser reutilizada e regredir o histórico (F-03-R2). Também faltava conferir, sob o lock, a base efetivamente persistida. A correção e as regressões estão em [TASK-007-PHASE-2-R3-REPORT.md](TASK-007-PHASE-2-R3-REPORT.md);
> - `EventStoreF03` tem **10** testes, não 11. Os 27 da R2 são 6 de namespace, 10 de eventos, 2 de durabilidade, 1 de status, 1 de I-04 e 7 de entrega.

**Restrições cumpridas:**

- tudo offline: sem preflight online, RPC, identidades reais, funding ou deploy;
- `network_writes_allowed=false`;
- contratos e `web/` intocados;
- nenhuma integração Git entre branches;
- arquivos só em `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`.

## 1. N-01 · namespace (prioridade alta)

**Causa.** `deploy predict` usava `salt_scheme.default_namespace` (`v2`), enquanto `Pipeline._open` gravava o literal `v1` quando o parâmetro era omitido. Com o mesmo deployer, eram quatro endereços diferentes, e a validação interna não percebia porque conferia a coerência dentro do namespace gravado.

**Correção.** Uma regra única, `pipeline.resolve_namespace`, usada pela previsão, pela criação do run, pela derivação dos IDs e pela retomada:

- **Run existente:** vale sempre o namespace gravado. Manifests históricos, inclusive `v1`, são preservados. Um valor explícito diferente é recusado (`ManifestError`, código 5), tanto na retomada quanto no `predict`.
- **Run novo:** vale o valor explícito ou o padrão do plano. Não há fallback oculto: um esquema sem padrão exige valor explícito. `v1` fica reservado às instâncias de referência do pacote (`reserved_namespaces`).
- **Namespace ocupado:** um namespace já usado por outro run na mesma rede é recusado na criação e na previsão. Mesmo deployer + rede + namespace dão os mesmos endereços; cada cenário e cada repetição usam o seu (`v2-scn-c`, `v2-scn-c-r2`).
- **`predict` de um run já criado** informa `namespace_source: run_manifest` e confere o deployer gravado.
- A ajuda da CLI e as fixtures (`v2-fixture`) deixaram de citar `v1` como padrão.

**Regressões** (`test_phase2_r2.NamespaceParity`, 6 testes): os quatro IDs previstos são iguais aos persistidos no padrão `v2`, com namespace explícito e na retomada pelo `predict`. Também cobrem:

- manifest histórico `v1` preservado;
- mudança silenciosa recusada;
- `v1` reservado e ausência de padrão recusados;
- três runs (padrão, `v2-scn-c` e `v2-scn-c-r2`) com 12 IDs distintos;
- `run_id` sozinho não muda o salt.

## 2. F-03 · ingestão de eventos (Codex B §6)

`events.Ingestor` foi reescrito como store durável por (rede, Gate):

| Critério do §6 | Implementação |
| --- | --- |
| Estado temporário por página, descartado em exceção | A página é aplicada a uma cópia e gravada inteira ou nada. A reprodução da R1 (inserção fantasma após exceção) foi eliminada |
| Avanço associado ao cursor de origem e à geração | `ingest_page(page, from_cursor, next_cursor, expected_generation)`. `from_cursor` precisa ser o cursor gravado, e a geração esperada é conferida |
| Cursores opacos | Comparados só por igualdade, nunca ordenados ou interpretados. Uma página antiga é recusada sem retroceder o cursor (reprodução da R1). A ordem dos eventos é (ledger, ordinal de chegada), nunca a string do id |
| Persistência conjunta | Num único arquivo, com digest do estado: eventos aceitos (com a forma bruta), rejeições deduplicadas (motivo, cursor e índice de origem, contagem), cursor, geração, última página e digest das provas |
| Conflito | Mesma identidade com conteúdo diferente gera `EventConflict`: nada é gravado e o checkpoint anterior fica |
| Revalidar ao carregar | Todo evento é decodificado de novo contra as provas atuais (reprodução da R1: linhas sobreviviam a um mapa vazio). Digest do estado conferido; arquivo truncado é recusado |
| Separação por rede e Gate | Um arquivo por fonte; evento de outra rede é rejeitado; duas redes intercaladas no mesmo diretório |
| Escritor único e durabilidade | `durable.exclusive_writer` (flock) e `durable.atomic_write_bytes` (temporário único, fsync, rename, fsync do diretório). Uma falha **antes** da troca não avança nem a memória nem o disco. *(Corrigido na R3: uma falha **depois** da troca deixa o disco à frente da memória; a instância passa a ser invalidada e exige `reload()`, e toda atualização confere sob o lock a base persistida.)* |
| Rejeição repetida não bloqueia a página | A rejeição é registrada e o cursor avança. Uma rejeição de evento emitido pelo próprio Gate bloqueia `reconcile` até ser resolvida |
| Entrada operacional | `Ingestor.from_manifest` exige validação integral (§3) e obtém o Gate do deploy comprovado |

**Regressões** (`test_phase2_r2.EventStoreF03`, 10 testes; a R2 dizia 11 por engano):

- página abortada;
- cursores opacos, página obsoleta e reentrega;
- mesmo ledger e transação partida;
- páginas inconsistentes e lacuna;
- rejeições persistidas;
- falha de disco e interrupção antes e depois da troca;
- revalidação e adulteração;
- duas redes e dois Gates;
- escritor único;
- entrada operacional.

Os 7 testes de eventos da R1 foram adaptados à API nova com o mesmo objetivo. As condições de aceitação continuam verificadas em `decode` e no registro de rejeições.

**Ingestão contínua não liberada.** Falta observar a forma real de `getEvents` e do cursor (I-03).

## 3. Confirmação e recuperação

- **`deployment_status`** agora aplica o perfil estrito antes de resumir. O controle do Codex B (oito escritas sem prova, que davam `verified`) é recusado. O resumo puro ficou privado (`_stage_status`) e só é usado depois da validação de publicação.
- **Validação integral antes da ingestão:** `confirmed_from_manifest` exige o perfil estrito contra o plano e o digest do plano, a rede da fonte, o `run_id` e o digest do manifesto que o registro de deployment publicou.
- **I-04, tratamento conservador:**
  - sem resposta terminal o passo continua `unknown` e nunca é reenviado, nem com `--retry-failed`;
  - a consulta `NOT_FOUND` fica registrada e vinculada ao hash;
  - um novo run na mesma rede é recusado enquanto outro tiver escrita `unknown`, salvo `--acknowledge-unknown RUN`, registrado no novo manifesto (`acknowledged_unknown`, com a nota "abandoning a run does not undo its possible effects");
  - o namespace do run abandonado continua ocupado;
  - a docstring de `reconcile`, que ainda citava `never_signed`, foi corrigida.
- **Plano** (revisão `phase-2-r2-offline`, 68 passos, sem comando incompleto):
  - R-04 foi retirado (Codex A: TASK-004_FINAL e V2_PACKAGE_FINAL `PASS`);
  - os uploads, que são as primeiras escritas, ficam bloqueados por I-01 e I-04;
  - os quatro deploys ficam bloqueados por I-03 (codificação dos construtores);
  - bloqueios: I-01, I-02, I-03, I-04, P2-IDENTITIES e P2-ONLINE.

**Regressões:** `DeploymentStatusNeedsProof`, `UnknownOutcomeI04` e dois testes de `test_pipeline` que passaram a reconhecer explicitamente o run pendente.

## 4. C-01 · entrega

**Caminho.** A brief chegou truncada no caminho ("Caminho aprovado para a a256>.json"). Adotei o caminho do Codex C: `public/testnet/current.json` e `public/testnet/feeds/feed.v1.<sha256>.json`, relativos à raiz do site. Detalhes em TASK-007-FEED-INTEGRATION §5.2.

**Correções no produtor e no verificador:**

- tamanho e SHA-256 calculados sobre os **bytes brutos**, antes do UTF-8. A reprodução do Codex B e do Codex C (CRLF de 28 592 para 29 662 bytes, que passava) agora é recusada;
- o arquivo endereçado, quando já existe, é comparado byte a byte;
- `generated_at`, `feed_kind` e `projection` precisam ser exatamente iguais, inclusive no tipo, e `schema_version` precisa ser v1;
- o ponteiro tem os campos fixos, o caminho exato e um digest de 64 hex minúsculos que coincide com o nome do arquivo;
- `bytes` precisa ser um inteiro não booleano, e o alvo, um arquivo regular;
- só uma projeção pública válida é entregue;
- escritor único com o lock ao lado do diretório servido (nenhum arquivo oculto nem temporário servido), troca atômica com fsync, e o ponteiro só é trocado depois que o conteúdo está durável;
- `feed publish` grava os bytes exatos e o `.sha256` lateral sobre eles. `feed validate --digest` também confere os bytes.

**Fixtures para o consumidor web:** `infra/testnet/examples/delivery/`, 22 casos em `cases.json`, com veredito em produção, veredito com fixtures e categoria do primeiro problema. O `.gitattributes` local (`-text`) preserva os bytes.

**Regressões** (`test_phase2_r2.DeliveryC01`, 7 testes):

- os 22 vetores com o veredito documentado;
- CRLF e truncamento;
- cada metadado isolado;
- reentrega byte a byte e recusa de feeds inválidos;
- escrita interrompida, mantendo o ponteiro anterior;
- escritor único com leitor concorrente: 30 trocas sem nenhuma leitura mista;
- CLI com sidecar exato.

## 5. Documentação

- **C-05:** `ineligible` → `recipient_ineligible`; `issuer` é o ator, nunca um motivo.
- **Namespace:** referências a `v1` corrigidas no RUNBOOK, em TASK-004-INTEGRATION, em PHASE-1-INFRASTRUCTURE e na ajuda da CLI. Os relatórios históricos receberam um aviso de que esta rodada prevalece.
- **Contagens:** errata da R1 (`test_pipeline` +3 líquidos, de 71 para 74).
- **R-04 e E-01, I-01 a I-04, F-03, C-01** e as limitações de recuperação, indexação e entrega: TASK-007-DEPENDENCIES §000.
- **RUNBOOK:** abandonar um run não desfaz efeitos.
- **EVIDENCE:** store de eventos e `deployment_status`.

## 6. O que continua bloqueado

O bloqueio de rede e os requisitos de deployment não atendidos ficam como estão:

- I-01: integração dos branches;
- I-02 e I-03: rede autorizada;
- I-04: política de recuperação, antes da primeira escrita;
- A-05 e P2-IDENTITIES;
- P2-ONLINE;
- autorização de deployment;
- leitor web do ponteiro (Claude C);
- ativação pública.

O commit depende de autorização da coordenação.

## 7. Validação

| Verificação | Resultado |
| --- | --- |
| Testes | **324**, todos OK, sendo os 297 anteriores preservados e 27 novos em `test_phase2_r2.py` |
| Testes ajustados (comportamento revisado de propósito) | 7 de eventos da R1 migrados para a API durável; 2 de entrega da R1 (fixture só com `--allow-fixtures`; nenhum arquivo oculto servido); 5 de plano e namespace (padrão `v2` em vez do `v1` implícito, bloqueios I-03/I-04 em vez de R-04, um segundo run com namespace próprio); 2 de confirmação (reconhecimento explícito do run pendente) |
| Cópia limpa isolada (`env -i`, HOME e TMPDIR vazios, repositório git de rascunho, toolchain 1.100.1 no PATH) | Python 3.14.2: 324 OK, **0 skip**. Python 3.9.6: 324 OK, **0 skip**. Nenhum diretório privado criado |
| Mutações (cópia temporária, uma proteção desligada por vez) | R1 10/10, Fase 2 13/13, Fase 2 R1 19/19 (dois padrões atualizados para o código reescrito), **Fase 2 R2 26/26**. A mutação "temporário com nome fixo" sobreviveu na primeira passada e levou a uma regressão nova (symlink plantado no temporário previsível) |
| `schema check`, `scenarios check`, `check-set` task-004/task-005, `deploy plan` | ok (plano `ae85b38b…`, `network_writes_allowed=False`) |
| `deploy predict` (padrão) | `v2`, `plan_default`; IDs `CA4V32LYGSC3…`, `CCGFQPP6PBOB…`, `CB433R5ZDDKM…`, `CBVJLGBWWPZ3…`, os mesmos da regra da CLI no parecer do Codex B e agora também os persistidos |
| Feed público | vazio, `public_confirmed`; `feed validate --public --digest` ok |
| Vetores C-01 | `ok-empty` aceito; `crlf` recusado (código 9); 22/22 com o veredito documentado |
| Privacidade | sem nomes, e-mails, caminhos pessoais, seeds `S…` ou chaves. As ocorrências são casos sintéticos dos testes do sanitizador e documentação dos campos sanitizados |
| Escopo | nada fora de `scripts/testnet/**`, `infra/testnet/**`, `tests/testnet/**` e `docs/TASK-007-*.md`; nenhum arquivo rastreado alterado; sem `__pycache__` ou `target/`; `$HOME/.config/stellar-mandate` inexistente |

A captura final e o inventário estão no relatório do chat, porque mudam a cada edição deste arquivo.
