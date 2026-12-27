# TASK-004: Implementação local dos quatro contratos Wasm

Estado: **TASK-004_READY_FOR_INDEPENDENT_REVIEW** (24/12/2026), base `97a9c6a`, branch `feat/task-002-router-atomicity`.

Entradas:
- `<plano:TASK-004>` (planejamento, SHA-256 `d184d5d678514bd2496eecfbc8873a3d8e2f7ae1786ea0ae4aa72125c18334f5`);
- autorização de continuidade;
- implementação A9-H da TASK-002, revisada e remediada (`docs/TASK-002-REMEDIATION.md`).

Restrições cumpridas:
- sem deploy, financiamento, RPC ou identidades de rede;
- sem commit, push ou merge;
- `web/` e a infraestrutura da TASK-007 intocados;
- sem acesso a repositórios de outros projetos.

> **Escopo da evidência.** Tudo é execução **local**. Os testes "wasm" carregam os artefatos reais (`evidence/task-004/wasm/*.wasm`) no host de teste do soroban-sdk 28.0.0 (env-host 28.0.2, VM Wasm). Os testes "native" usam os mesmos contratos compilados como Rust nativo. Nenhum resultado é de Testnet.

> **Errata e remediação (revisão independente da TASK-004, revisor independente, PASS_WITH_CONDITIONS; 24/12/2026).** O registro completo está em `docs/TASK-004-REMEDIATION.md`. Correções nesta página:
> - **W-01:** os `evidence/task-004/spec/*` publicados contêm o log do CLI na linha 1 e não servem para consumo. Use o pacote limpo `dist/mandate-interfaces/v1/` (§3).
> - **W-02:** as evidências oficiais passaram a ser geradas numa raiz de compilação nova por execução, com hash dos executáveis (`evidence/task-004-r1/`).
> - **W-03:** a ABI agora é comparada por completo com arquivos de referência. O INIT-03 reinvoca os construtores com argumentos válidos e exige a causa exata. Criações negativas exigem instância ausente e ledger inalterado. O SP-8b exige trace de autenticação e ledger integral. A afirmação de controle pareado foi restrita (§5).
> - **W-05:** a comparação da suíte portada aceita só as 3 linhas T18 verificadas.

## 1. Resumo

| Item | Resultado |
|---|---|
| Contratos | `contracts/{mandate-gate,executor,rwa-token,demo-identity}`. Quatro crates `no_std`, `cdylib + rlib`, independentes. |
| Interfaces | `crates/mandate-interfaces`: tipos, erros, tuplas assinadas, salts e clientes declarados. O Executor depende **só** dele. |
| Build | `stellar contract build --locked` (CLI 28.1.0). Quatro artefatos (§3). Duas compilações limpas e isoladas, idênticas byte a byte. |
| Testes TASK-004 | **27 cenários × 2**: 27 `::native` e 27 `::wasm`, todos aprovados. Mais 1 de ABI (Wasm) e 1 de custos (native × Wasm). Paridade: as **139** linhas ROW nativas são iguais às Wasm. |
| Cobertura da TASK-002 | A suíte completa (**51**) roda contra os contratos **extraídos**. A evidência é idêntica à da referência nativa, salvo as 3 linhas T18 que nomeiam `created` e os novos caminhos. |
| Matriz §12 | 62 identificadores, todos presentes nos dois modos: INIT, ID, MINT, APPR, AUTH, AT, ST, J-1/J-2, SP-3/8/9, T10 e T16 (§5). |
| Jornadas | Controle 800 / 200 / 200, consumo 100/100, seq 2/2. Revogação seletiva 850 / 150 / 250, consumo 100/50, seq 2/1. Iguais em native e Wasm (§6). |
| Custo | `execute` Wasm: 4 010 448 instruções, contra 1 117 761 nativo (3,59×), com as mesmas escritas (6 entradas, 872 B). Detalhes na §7. |
| Reprodução | `scripts/build-and-test-task-004.sh`. Saída ≠ 0 em qualquer falha; contagens exatas; resultados ligados ao manifesto das fontes. |

## 2. Estrutura e decisões

```text
Cargo.toml                 workspace (resolver 2), dependências fixadas e perfil release do plano §11
rust-toolchain.toml        1.100.1 (toolchain já instalada; sem `targets`, para nunca baixar nada)
contracts/mandate-gate/    MandateGate (A9-H), extraído de reference/task-002-native/src/gate.rs
contracts/executor/        Executor (A9-H), extraído de reference/task-002-native/src/executor.rs
contracts/rwa-token/       token sobre OpenZeppelin RWA/Base 0.8.0
contracts/demo-identity/   identidade de demonstração administrável
crates/mandate-interfaces/ ABI compartilhada
integration-tests/         harness TASK-004 (src/harness.rs), testes (tests/*.rs) e a suíte TASK-002 portada (src/{tests,signed,phase2})
reference/task-002-native/ implementação nativa congelada antes da extração (MANIFEST.sha256), fora do workspace
spikes/task-002-a9h/       spike da Fase 1C (intocado), fora do workspace
scripts/                   reproduce-task-002.sh e build-and-test-task-004.sh
evidence/task-004/         artefatos, specs, logs, resultados e manifestos
```

| Decisão da autorização | Implementação |
|---|---|
| 1. A TASK-002 revisada prevalece | O Gate e o Executor foram extraídos por geração mecânica a partir da referência. A lógica fica idêntica, exceto `pub(crate)` → `pub` (§2.1). As diferenças em relação ao plano estão em `docs/TASK-004-CONTRACT-INTERFACES.md` §7. |
| 2. Endereços determinísticos | Os salts são SHA-256 dos rótulos do plano §8. As quatro instâncias nascem nos endereços previstos, e isso é verificado (INIT-01). |
| 3. Ordem Identity → Gate → Executor → Token | Obrigatória para o par Gate → Executor. Executor antes do Gate dá `Error(Storage, MissingValue)` (INIT-02). |
| 4. `Executor.__constructor(gate)` com WrongWiring | Mantido e compatível com o Wasm. O construtor do Executor Wasm chama `Gate.config()` do Gate Wasm (INIT-01/02). |
| 5. Executor mínimo e imutável | Exporta só `__constructor` e `execute`. A ABI do artefato tem só `ExecError`, sem tipos do Gate (teste de ABI). Não tem setter nem upgrade. |
| 6. `RWA::mint` + `created` autenticado | `token.mint` exige o emissor e `amount > 0`. O Gate `created` exige o token configurado, a autorização dele e `amount > 0`, e não grava nada (MINT-01–05). |
| 7. `Base::approve` pelo titular | `token.approve` delega ao OpenZeppelin. Não há `set_allowance` público (APPR-01–04). |
| 8. Identity independente e administrável | `set_eligible` só pelo admin, com evento `EligibilityChanged`. É explicitamente de demonstração: sem KYC e sem claims (ID-01/02). |
| 10. MDA / 0 decimais / 1000 / 400 / 200 | Tecnicamente compatível, nenhum ajuste necessário. Com decimais 0, as quantidades são unidades inteiras (`interfaces` §2.3). |

### 2.1 Extração sem alterar a lógica revisada

| Contrato | Diferença em relação à referência |
|---|---|
| Gate | (a) tipos, erros e `attest_args`/`agent_args` vêm de `mandate-interfaces`, com conteúdo idêntico; (b) funções internas `pub` em vez de `pub(crate)`, que não são funções de contrato; (c) a struct se chama `MandateGate` e as funções são implementadas via `impl GateInterface for MandateGate`; (d) **novo** hook `created`, função `on_created`. |
| Executor | (a), (b) e (c), mais a dependência só de `mandate-interfaces` (antes importava `crate::gate`). O diff do bloco lógico se resume à visibilidade. |

A prova funcional da extração é a suíte TASK-002 completa rodando contra os crates extraídos. O `integration-tests/src/lib.rs` reexporta os crates com os caminhos que a suíte já usava. A evidência é **idêntica byte a byte** à da referência em 217 das 220 linhas, todos os custos inclusive. As 3 restantes são as linhas T18 (`created` e caminhos dos fontes).

Mudanças no port da suíte:
- `phase2/mod.rs`: `pub mod adversary` passou a `pub use crate::adversary`, um módulo compartilhado com o harness;
- `phase2/surface.rs`: caminhos dos fontes, leitura de `fn` de `impl Trait`, inclusão de `created` e o trecho do hook.

### 2.2 Token e identidade

O token não implementa o trait `RWAToken` nem `FungibleToken`, porque isso exportaria transferência direta, forced, recovery, burn, freeze, pause e setters. Ele expõe só a superfície do plano §5.3.

Com isso, toda movimentação chega ao Gate como `Delegated(spender)`. O Gate rejeita outro spender (`WrongSpender`) e outros tipos (`UnsupportedKind`). O AT-14 demonstra a rejeição de Standard, Forced e Recovery com um token fixture que expõe esses caminhos; isso cobre o RR-9.

O registro de elegibilidade tem TTL de `min(535 680, max_ttl)` ledgers, cerca de 31 dias. Na primeira medição, a extensão até `max_ttl` gerava uma estimativa de taxa de 8,05 M stroops por chamada; com o limite, caiu para 0,70 M (§7).

## 3. Artefatos (SHA-256 e tamanho)

| Arquivo | Bytes | SHA-256 |
|---|---:|---|
| `mandate_gate.wasm` | 13 712 | `fb237fa9a96dd1567840585e52a6365450e2ad54d13b8480829b71212ea8ed7d` |
| `executor.wasm` | 3 473 | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` |
| `rwa_token.wasm` | 12 218 | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` |
| `demo_identity.wasm` | 2 202 | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` |

- Metadados de cada artefato: `rsver 1.100.1`, `rssdkver 28.0.0#48d50671…`, `rssdk_spec_shaking 2`, `cliver 28.1.0#c0f4d0da…` (`evidence/task-004/spec/*.meta.txt`).
- Specs: `dist/mandate-interfaces/v1/spec/*.json` e `*.rs`, limpos e validados (W-01). Os `evidence/task-004/spec/*` são históricos e inválidos para consumo: a linha 1 é log do CLI.
- Os testes Wasm imprimem o hash instalado em cada endereço, e o script exige que seja igual a `artifacts.txt`. Bytes testados = bytes registrados.
- Reprodutibilidade: segunda compilação com `CARGO_TARGET_DIR` limpo e separado, idêntica byte a byte. Limite: mesma máquina e mesmo caminho do repositório. O CLI remapeia só o caminho do registro de crates (`--remap-path-prefix`); outro caminho de checkout não foi testado.
- Grafos de produção (`cargo tree -e normal --target wasm32v1-none`): sem `testutils`, `ed25519-dalek`, `rand_core` ou `integration-tests` nos cinco crates.
- O comando `cargo build … --target wasm32v1-none` do plano §11 **não** foi usado como build definitivo.

### 3.1 Cargo.lock

Os 218 pacotes externos (nome, versão, origem e checksum) são **idênticos** aos do lock da TASK-002. O script confere isso. Só mudaram membros do workspace: entraram `mandate-gate`, `executor`, `rwa-token`, `demo-identity`, `mandate-interfaces` e `integration-tests`; o `mandate-spike` saiu da raiz e foi para `reference/`. O diff completo está em `evidence/task-004/cargo-lock.diff`.

Novas dependências diretas de teste já estavam no lock: `soroban-spec =28.0.0` (leitura da ABI nos testes).

## 4. Testes

### 4.1 Harness (`integration-tests/src/harness.rs`)

- `Demo::deploy(kind, opts)` calcula os quatro endereços e cria Identity, Gate, Executor e Token nos endereços previstos.
  - **Wasm**: upload dos artefatos reais e criação por `deployer().with_address(deployer, salt).deploy_contract(..)`, autorizada por assinatura Ed25519 do deployer sobre `CreateContractV2HostFn`.
  - **Native**: `register_at` das structs nativas nos mesmos endereços.
- Bootstrap só por APIs públicas, com autorização real:
  - `set_eligible`, pelo admin;
  - `mint`, pelo emissor;
  - `approve`, pelos titulares;
  - `issue`, pelo titular e pelo emissor.
- Nenhuma chamada a `mock_auths`, `mock_all_auths` ou `as_contract` de escrita. A exceção são os cenários rotulados **ARTIFICIAL** (ST-07/08), em que o estado não é alcançável pela API. `as_contract` só lê o TTL no ST-11.
- Toda rejeição feita por `with` exige o snapshot tipado igual ao anterior e a **cópia integral do ledger** igual também. Isso cobre todas as negativas de função. Desde a remediação W-03, as criações negativas, que passam por `create` e não por `with`, também exigem instância ausente e ledger inalterado. No modo nativo é tolerada só a entrada `ContractCode` de marcação que o `register_at` do testutils grava antes do construtor. O snapshot cobre saldos, supply, três allowances, Grants e States dos ids 1–4 e 99, três contextos e elegibilidade.
- A causa vem do decodificador estruturado (campos XDR do evento) e é conferida contra o `Error` da raiz.
- Rótulos: `native`, `wasm`, `+adv` (Executor adversarial **nativo** de teste no endereço do Executor, com Gate, token e identidade no modo indicado) e `+fixture` (compliance Noop de teste).

### 4.2 Arquivos e contagens

| Arquivo | Cenários | Conteúdo |
|---|---:|---|
| `tests/initialization.rs` | 6 | INIT-01–03, ID-01/02, MINT-01–05, APPR-01–04 |
| `tests/authorization.rs` | 3 | AUTH-01–13 |
| `tests/atomicity.rs` | 9 | AT-01–14 |
| `tests/state.rs` | 3 | ST-01–11 |
| `tests/journeys.rs` | 6 | J-1, J-2, SP-3, SP-8, SP-9, T10, T16 |
| `tests/abi.rs` | 1 (só Wasm); 2 após a remediação | Nomes exportados e, desde W-03, a ABI canônica completa comparada com `integration-tests/abi/v1` |
| `tests/resources.rs` | 1 (native e Wasm) | custos comparados |
| `src/{tests,signed,phase2}` | 51 | suíte TASK-002 contra os contratos extraídos (native) |

Cada cenário gera `<cenário>::native` e `<cenário>::wasm` pela macro `both!`. O script roda os dois filtros separadamente e confere 27 e 27.

### 4.3 Limitação do host de teste: criação via relay

No soroban-env-host 28.0.2 (testutils), verificar uma conta nativa customizada durante uma criação disparada fora de qualquer frame de invocação gera `RefCell already mutably borrowed`. Por isso, a criação Wasm nos testes passa por `Launcher.create`, um relay de teste que só chama `deploy_contract`.

A autorização continua sendo a do deployer sobre `CreateContractV2HostFn`, e a derivação (deployer, salt) é a da rede. Na rede, a conta deployer submete `CreateContractV2` diretamente. Os custos de criação na §7 incluem o frame nativo do relay.

## 5. Matriz de aceite (plano §12)

O resultado é o mesmo em `native` e `wasm`, com paridade verificada pelo script. **Precisão (W-03):** toda negativa verifica rollback integral, mas os controles positivos são **compartilhados por cenário**, um ou mais por teste. Não há um controle pareado independente para cada negativa, como pede literalmente o §12. Os controles com rótulo próprio aparecem na tabela.

| IDs | Cenários e resultados observados | Critério |
|---|---|---|
| INIT-01 | 4 instâncias nos endereços previstos (deployer + salt). Hash do código em cada endereço = SHA-256 do artefato (Wasm). Configuração cruzada: `admin`; `config`; `compliance`, `identity_verifier` e `issuer` do token; metadados; e `(gate, token)` na instância do Executor. Salts publicados conferidos. | ✅ |
| INIT-02 | Executor fora do endereço da Config → `WrongWiring`. Executor antes do Gate → `Error(Storage, MissingValue)`. Gate com `issuer == token` → `InvalidConfig`. Gate com `issuer == Gate` → `InvalidConfig` (F2-02). Token com `compliance == identity` → `TokenError::InvalidConfig` (#4002). Controle Ok. | ✅ |
| INIT-03 | 43 nomes de setter, upgrade, transferência privilegiada e `x_*` nos 4 contratos → função ausente (`MissingValue`). Os 4 construtores não são reinvocáveis. | ✅ |
| ID-01/02 | O admin habilita e remove. Um terceiro gera `Auth(issuer)` (o admin). Conta sem registro → `NotEligible`. | ✅ |
| MINT-01 | O emissor emite. O trace mostra `token.mint → identity.verify_identity → gate.created`. Saldo e supply sobem; mandatos, contextos e allowance ficam intocados. | ✅ |
| MINT-02 | O titular tenta emitir → `Auth(issuer)`. | ✅ |
| MINT-03 | Conta inelegível → `Identity(#1)`. `amount = 0` → `#4001`. | ✅ |
| MINT-04 | Compliance de teste rejeita `created` → `Fixture(#7001)`. Saldo e supply do token revertidos para 0. | ✅ |
| MINT-05 | Token não configurado no Gate (mesmo artefato) → `Gate::WrongToken`. Terceiro chama `Gate.created` → `Auth(token)`. | ✅ |
| APPR-01 | Aprovação 123; nova aprovação substitui a anterior; execute Ok com 350 restantes. | ✅ |
| APPR-02 | Aprovação sem o titular → `Auth(holder)`. | ✅ |
| APPR-03 | Aprovação zero revoga, e o execute dá `Token(#101)`. | ✅ |
| APPR-04 | `live_until` no passado → `#102`. Allowance que expira em L+5 é lida como 0 em L+6, e o execute dá `#101`. | ✅ |
| AUTH-01–03 | `issue` com os dois → Ok. Sem o titular → `Auth(holder)`. Sem o emissor, ou com um terceiro no lugar dele → `Auth(issuer)`. | ✅ |
| AUTH-04–08 | Agente correto → Ok, com contabilidade conferida. Ausente, incorreto, titular no lugar do agente, valor alterado ou destino alterado na assinatura → `Auth(nova)`. Destino diferente do Grant → `PairMismatch`. | ✅ |
| AUTH-09–13 | Sequência antiga, replay e assinatura expirada → `Auth(nova)`. Revogação depois da assinatura → `Revoked`, e o outro mandato continua. Entrada assinada para outra rede → a verificação Ed25519 da própria conta recusa (`Error(Crypto, InvalidInput)`, emitido por `nova`). | ✅ |
| AT-01 | Caminho válido: contexto consumido, `corr` = `last_corr`. Trace observado e uma única autorização de conta (agente, tupla `move`). | ✅ |
| AT-02 | Identidade perdida → `Identity(#1)` e revert. Controle com a mesma entrada Ok. | ✅ |
| AT-03 | Allowance insuficiente → `#101`. Controle Ok. | ✅ |
| AT-04 | Atestação ausente → `Auth(executor)`. | ✅ (+adv) |
| AT-05 | Atestação divergente (id, amount, corr, to) → `Auth(executor)`. Atestação sem agente → `Auth(nova)`. Controle Ok. | ✅ (+adv) |
| AT-06 | Resíduo no mesmo ledger, sem stage nem atestação, ou com corr novo → `Auth(executor)`. Reatestação sem credencial → `Auth(ember)`. **Limite SP-4c**: reatestação com credencial válida → Ok (premissa RR-1). | ✅ com limite |
| AT-07 | Resíduo de L reatestado em L+1 → `StaleContext`. Execute honesto sobrescreve. | ✅ (+adv) |
| AT-08/09 | Par divergente → `NoContext`. Valor divergente → `ContextMismatch`. | ✅ (+adv) |
| AT-10 | Compliance sem consumo → `NotConsumed`. Saldo, allowance e contexto revertidos. Controle Ok. | ✅ (+fixture) |
| AT-11 | Entrada do id 1 usada no id 2 → `Auth(ember)`. Resíduo do id 2 não bloqueia o id 1. | ✅ |
| AT-12 | Outro titular: `from` trocado → `PairMismatch`; tupla com outro `from` → `Auth(nova)`; id 3 do holder2 Ok, com saldos e allowances separados. | ✅ |
| AT-13 | Terceiro em nome do token → `Auth(token)`. Token não configurado → `WrongToken`. Terceiro em `stage` → `Auth(executor)`. Outro spender com allowance própria → `WrongSpender`, com allowance intacta. | ✅ |
| AT-14 | O token real não exporta `transfer`, `forced_transfer` nem `recover_balance`. Num token fixture, ligado a um segundo Gate do mesmo artefato, Standard, Forced e Recovery dão `UnsupportedKind`. | ✅ |
| ST-01–05 | Valor 0 ou −5 → `InvalidAmount`. Cap excedido → `CapExceeded`. Cap exato Ok, e +1 depois disso → `CapExceeded`. Último ledger válido Ok; ledger seguinte → `Expired`. Revogado → `Revoked`; revogação repetida Ok. | ✅ |
| ST-06 | Grant ausente → `UnknownMandate` (execute e revoke). | ✅ |
| ST-07 | ARTIFICIAL: State ausente → `NoState`. Reemissão → `AlreadyIssued`. | ✅ artificial |
| ST-08 | ARTIFICIAL: estouro de i128 e de u32 → `Overflow`. | ✅ artificial |
| ST-09 | Revogação individual: Ember rejeitada, Nova continua. Allowance e State(1) preservados. | ✅ |
| ST-10 | Allowance esgotada por um mandato afeta o outro (`#101`), mesmo com cap livre. | ✅ |
| ST-11 | Depois do TTL (18 270), `spent`, `seq` e `revoked` são preservados pela restauração do testutils. | ✅ **local** |
| Plano §12, último parágrafo | TASK-002 portada (16 cenários e matriz do adendo) contra os contratos extraídos. Regressões R-1 a R-5 e SP-4a/b/g na suíte portada. Dois titulares (AT-12, T09). Falhas do token (AT-02/03, MINT-03/04). Standard, Forced e Recovery (AT-14). Fixtures separadas para defeituosos (`+adv`, `+fixture`). | ✅ |

## 6. Jornadas financeiras

Mesma sequência da TASK-001 (`README.md`), com unidades inteiras.

| Jornada | Modo | Titular | Destinatário | Allowance | Consumo Nova/Ember | Seq | Supply |
|---|---|---:|---:|---:|---|---|---:|
| J-1 controle | native | 800 | 200 | 200 | 100 / 100 | 2 / 2 | 1500 |
| J-1 controle | wasm | 800 | 200 | 200 | 100 / 100 | 2 / 2 | 1500 |
| J-2 Ember revogada | native | 850 | 150 | 250 | 100 / 50 | 2 / 1 | 1500 |
| J-2 Ember revogada | wasm | 850 | 150 | 250 | 100 / 50 | 2 / 1 | 1500 |

## 7. Custos: nativo × Wasm

Medição pelo testutils (`cost_estimate`), mesma sequência e mesma fixture. São números relativos: incluem a VM no Wasm, mas não são taxa de rede. A execução repetida com os mesmos artefatos deu valores idênticos.

| Operação | Instr. native | Instr. Wasm | × | Mem. native | Mem. Wasm | Escritas (entradas / bytes) |
|---|---:|---:|---:|---:|---:|---|
| set_eligible | 533 289 | 856 131 | 1,61 | 31 988 | 1 233 444 | 2 / 204 |
| mint | 672 476 | 1 849 749 | 2,75 | 60 835 | 2 574 736 | 3 / 324 |
| approve | 564 143 | 958 672 | 1,70 | 39 716 | 1 254 087 | 2 / 368 |
| issue | 1 154 052 | 1 631 444 | 1,41 | 96 980 | 1 315 592 | 4 / 692 |
| execute | 1 117 761 | 4 010 448 | 3,59 | 143 999 | 4 045 280 | 6 / 872 |
| execute (2º id) | 1 135 860 | 4 035 658 | 3,55 | 139 394 | 4 039 839 | 6 / 872 |
| revoke | 557 896 | 982 540 | 1,76 | 36 589 | 1 251 765 | 2 / 288 |

Criação Wasm (via relay de teste): identity 1 118 611, gate 1 348 995, executor 1 627 530 (o construtor lê `Gate.config`), token 1 356 853 instruções.

Observações:
- As escritas são iguais nos dois modos. O custo extra do Wasm é de CPU e memória: instanciação da VM e execução de quatro contratos no `execute`.
- O `execute` Wasm lê 22 entradas, contra 18 no nativo; a diferença inclui as entradas de código.
- A estimativa de taxa do `issue` é alta (18,8 M stroops nativo e 36,0 M Wasm) por causa da política de TTL N-06. O `issue` estende Grant, State e a **instância** até cerca de 18 270 ledgers. No Wasm, estender a instância também estende o código (13,7 KB), o que dobra o aluguel estimado.
  - É consequência direta da política revisada.
  - Na Testnet, o custo deve ser medido por simulação; é um ponto para o RR-6.
  - Se for preciso, uma alternativa seria estender a instância por manutenção externa, e não a cada `issue`. Isso não foi feito, para não alterar o Gate revisado.
- O delta da atestação (+25 547 instruções nativas) continua medido na suíte portada. A decomposição em Wasm não foi feita: exigiria variantes Wasm das baselines A3+A9.

## 8. Reprodução

```bash
./scripts/reproduce-task-002.sh       # referência nativa TASK-002 (51 testes, evidência em evidence/task-002-remediation/)
./scripts/build-and-test-task-004.sh  # build Wasm + ABI + suítes TASK-002 portada e TASK-004 native e Wasm
```

O `build-and-test-task-004.sh` usa a evidência da referência para a comparação da suíte portada. Rode o `reproduce-task-002.sh` antes.

Passos do script:
1. Versões e `sources.sha256`.
2. Pacotes externos do lock idênticos aos da TASK-002.
3. Grafos de produção sem dependências de teste.
4. `stellar contract build --locked --out-dir evidence/task-004/wasm`.
5. Segunda compilação limpa, comparada byte a byte.
6. Specs JSON, Rust e meta.
7. Suíte TASK-002 portada (51 e 35) com diff contra a referência; só T18 pode mudar.
8. TASK-004 native (27) e Wasm (27) separados, mais ABI (1) e custos (1). Famílias exatas e 62 IDs em cada modo.
9. Paridade native × Wasm.
10. Hashes carregados pelos testes = `artifacts.txt`.
11. Fontes inalteradas; `run-manifest.txt`.

Requisitos:
- Rust 1.100.1 com o target `wasm32v1-none`;
- stellar-cli 28.1.0;
- cache do Cargo com as dependências do lock.

Não há rede, contas, chaves em disco nem RPC.

## 9. Critérios de conclusão (plano §18)

| Critério | Situação |
|---|---|
| Quatro Wasm independentes, sem `cfg(test)` ou `testutils` em produção | ✅ (§3) |
| Bootstrap sem `as_contract`, construtores explícitos, configuração verificável | ✅ local (§4.1, INIT-01) |
| Ciclos resolvidos por endereços previstos e conferência de hashes | ✅ local: INIT-01 confere o hash no endereço. Falta conferir na rede. |
| Executor mínimo, A9-H obrigatória, autorização independente do agente | ✅ (ABI, AT-04/05, AUTH-04–08) |
| Allowance compartilhada e aprovação autenticada pelo titular | ✅ (APPR, ST-10) |
| `RWA::mint` autorizado e `created` validado | ✅ (MINT-01–05) |
| Elegibilidade administrável por autorização real | ✅ (ID-01/02) |
| Regressões TASK-002 e integração dos quatro Wasm | ✅ (51 portados + 27 Wasm) |
| Rollback integral, política de TTL e restauração documentados | ✅ local (ledger integral; ST-11 e T13/T14 locais) |
| Versões, hashes, custos, ABI e manifesto registrados | ✅ manifesto **previsto** (salts e derivação). O manifesto confirmado de rede depende de deploy (infraestrutura, TASK-007). |
| Limitações, premissas e revisão independente | Limitações na §10. A revisão está pendente. |

## 10. Limitações e pendências de infraestrutura

1. **Sem Testnet nem RPC.** Ficaram sem validação na rede:
   - simulação, footprint, taxas e aluguel reais;
   - ordenação no mesmo ledger;
   - restauração (`RestoreFootprintOp`) e manutenção de TTL;
   - contas G e carteiras reais;
   - manifesto confirmado (ids, `wasmHash` instalado, ledger e tx de deploy).
2. **Relay de criação nos testes** (§4.3): na rede, a criação é direta.
3. **Executor adversarial só nativo**: os cenários `+adv` exercitam o Gate Wasm contra um Executor de teste nativo. O Executor definitivo é sempre o artefato Wasm nos cenários `wasm`.
4. **Eventos do Gate** (`mandate_issued`, `mandate_revoked`, `mandate_executed`): não implementados (interfaces §7). É uma decisão pendente.
5. **Custos**: os números são relativos, do testutils. O delta da atestação em Wasm não foi decomposto. A estimativa de aluguel do `issue` é alta (§7), e a verificação depende do RR-6.
6. **Reprodutibilidade**: provada na mesma máquina e no mesmo caminho. Para verificação pública, use `stellar contract build` em ambiente fixado ou `stellar contract build archive`, que não foi usado.
7. **SEP-41/SEP-57**: o token não expõe `transfer` nem os caminhos privilegiados. Não há alegação de conformidade integral.
8. **Limite SP-4c** (RR-1): continua dependendo do código no endereço do Executor (hash conferido no INIT-01 local, e a conferir na rede).

## 11. Arquivos

- Novos:
  - `Cargo.toml` (workspace) e `rust-toolchain.toml`;
  - `contracts/*`, `crates/mandate-interfaces` e `integration-tests/*`;
  - `scripts/build-and-test-task-004.sh`;
  - `docs/TASK-004-IMPLEMENTATION.md`, `docs/TASK-004-CONTRACT-INTERFACES.md` e `docs/TASK-002-REMEDIATION.md`;
  - `evidence/task-004/*`.
- Alterado: `Cargo.lock` (só membros do workspace, §3.1).
- Movidos: `src/` e o `Cargo.toml` da raiz anterior foram para `reference/task-002-native/` (`git status` mostra `D src/*.rs`). O conteúdo está preservado e verificado por `MANIFEST.sha256`.
- Atualizado: `README.md`.
- Intocados: `web/`, `spikes/`, `docs/TASK-002-*.md` (exceto o novo REMEDIATION), `evidence/task-002-phase2/` e `results.txt`.

TASK-004_READY_FOR_INDEPENDENT_REVIEW
