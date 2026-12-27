# TASK-004: Interfaces dos contratos Mandate

Estado: **interface v1 (TASK-004), histórica.** A ABI abaixo foi extraída dos artefatos Wasm reais (`stellar contract info interface`, `contractspecv0`). A versão atual, com os eventos do Gate, é a v2: `docs/TASK-005-CONTRACT-INTERFACES.md` e `dist/mandate-interfaces/v2/`.

> **Errata da revisão da TASK-004 (W-01, W-03, W-05; 24/12/2026).**
> - Os arquivos `evidence/task-004/spec/*.json` e `*.rs` publicados antes **não são consumíveis**: a primeira linha contém o log do CLI. Ficam como evidência histórica. Use o pacote limpo `dist/mandate-interfaces/v1/`: stdout separado do stderr, JSON validado, clientes gerados compilados e exercitados.
> - Antes, o teste de ABI comparava só nomes. Agora `integration-tests/tests/abi.rs` compara a ABI **completa** (argumentos, tipos, retornos, campos, uniões, códigos de erro e eventos) com `integration-tests/abi/v1/*.abi`.
> - Correções de precisão (W-05), aplicadas abaixo: `ctx` (§3.1) e interpretação dos códigos de erro (§6).

- Fonte de verdade em código: `crates/mandate-interfaces/src/lib.rs`, com tipos, erros, codificação das autorizações, salts e clientes declarados. Cada contrato implementa o trait correspondente com `#[contractimpl]`, e o compilador rejeita qualquer divergência entre a interface declarada e as funções exportadas.
- ABI gerada dos binários, limpa e versionada: `dist/mandate-interfaces/v1/spec/<contrato>.json` (JSON), `<contrato>.rs` (cliente Rust gerado), `abi/<contrato>.abi` (ABI canônica), `manifest.json` e `SHA256SUMS`. Os `.meta.txt` de `evidence/task-004/spec/` também começam pela linha de log; os metadados estão reproduzidos na §1.
- Nada aqui foi implantado nem consultado em rede. Endereços de Testnet dependem do endereço público do deployer, que não foi definido (§2).

## 1. Artefatos

Gerados por `stellar contract build --locked` (CLI 28.1.0, otimização padrão, `wasm32v1-none`, Rust 1.100.1, soroban-sdk 28.0.0, spec shaking v2). Duas compilações limpas e isoladas produziram bytes idênticos.

| Contrato | Arquivo | Bytes | SHA-256 |
|---|---|---:|---|
| MandateGate | `mandate_gate.wasm` | 13 712 | `fb237fa9a96dd1567840585e52a6365450e2ad54d13b8480829b71212ea8ed7d` |
| Executor | `executor.wasm` | 3 473 | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` |
| RWA Token | `rwa_token.wasm` | 12 218 | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` |
| Demo Identity | `demo_identity.wasm` | 2 202 | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` |

Os bytes testados ficam em `evidence/task-004/wasm/`, e `evidence/task-004/artifacts.txt` registra os mesmos hashes. Implante exatamente esses bytes ou recompile e confira o hash. O SHA-256 do arquivo é o hash que o host registra para o código (verificado no INIT-01).

## 2. Implantação determinística

### 2.1 Salts

Salt = SHA-256 dos bytes UTF-8 do rótulo (`mandate_interfaces::salt`). O INIT-01 confere os valores abaixo.

| Componente | Rótulo | Salt (hex) |
|---|---|---|
| Identity | `mandate:testnet:v1:identity` | `378959a775ac0e32333ee7fc4df5edbc8dbcebb9126440fd2a4693aa918d3532` |
| Gate | `mandate:testnet:v1:gate` | `7914230f3c2238227dfcedd783cbf4b9218c9513418cfe126e6317ce2aca338d` |
| Executor | `mandate:testnet:v1:executor` | `daeb27fadbf06a6bdce04a92b381f42fc10629e64db55df648f326b214a48c91` |
| Token | `mandate:testnet:v1:rwa-token` | `54765086577ea064cd73e8b5e297004533a9a28efb61135bbd95433bbd12bbd5` |

Endereço = `SHA-256(XDR(HashIdPreimage::ContractId { network_id, ContractIdPreimage::Address { address: deployer, salt } }))`, onde `network_id = SHA-256(passphrase da rede)`.

- O endereço depende da rede e do deployer. Os endereços locais dos testes não valem para a Testnet.
- Em Rust: `env.deployer().with_address(deployer, salt).deployed_address()`.
- Para uma nova implantação, versione o rótulo (`v2`).

### 2.2 Ordem obrigatória e argumentos dos construtores

| Ordem | Contrato | Construtor | Observação |
|---:|---|---|---|
| 1 | Identity | `__constructor(admin: Address)` | Só armazena. |
| 2 | Gate | `__constructor(cfg: Config)`, com `Config { issuer, token: T_previsto, executor: E_previsto }` | Exige quatro papéis distintos (6 desigualdades, inclusive `issuer != Gate`), senão `GateError::InvalidConfig` (#18). Não chama nenhum contrato. |
| 3 | Executor | `__constructor(gate: Address)` | Lê `Gate.config()`. Exige `config.executor == próprio endereço` e `config.token != gate`, senão `ExecError::WrongWiring` (#902). Guarda `gate` e `token` (lido da Config). **O Gate precisa existir antes.** Sem o Gate, a criação falha com `Error(Storage, MissingValue)` (INIT-02). |
| 4 | Token | `__constructor(issuer: Address, compliance: Address, identity: Address, decimals: u32, name: String, symbol: String)` | `compliance` = Gate. Exige `issuer`, `compliance`, `identity` e o próprio token distintos, senão `TokenError::InvalidConfig` (#4002). Só armazena. |

A criação é `CreateContractV2` (Wasm + construtor), autorizada pelo deployer com `SorobanAuthorizedFunction::CreateContractV2HostFn`. O teste assina essa autorização com Ed25519.

**Antes de habilitar uso** (RR-2), confira o manifesto:
- as quatro instâncias estão nos endereços previstos;
- o hash do executável de cada instância é igual ao artefato;
- `gate.config()` = (issuer, T, E);
- `token.compliance()` = G, `token.identity_verifier()` = I, `token.issuer()` = issuer;
- `identity.admin()` = admin.

O Executor não tem função de leitura. A instância dele guarda `ExKey::Gate` e `ExKey::Token`, que podem ser lidos pela entrada de ledger da instância (o INIT-01 faz isso).

### 2.3 Bootstrap da demonstração, só por APIs públicas

| Passo | Chamada | Autorização | Estado esperado |
|---:|---|---|---|
| 5 | `identity.set_eligible(holder, true)`, idem para o destinatário | admin | `is_eligible` = true |
| 6 | `token.mint(holder, 1000)` | emissor | saldo 1000, supply 1000. Hook `created` do Gate chamado. |
| 7 | `token.approve(holder, E, 400, live_until)` | titular | `allowance(holder, E)` = 400 |
| 8 | `gate.issue(1, Mandate{holder, Nova, payee, 200, expires})` e `issue(2, …Ember…)` | titular **e** emissor | Grant e State criados juntos: `State{0, 0, false, 0}` |
| 9 | `executor.execute(id, holder, payee, amount)` | agente (tupla `move`, §4) | ver §6 |

Convenções propostas, tecnicamente compatíveis e usadas nos testes:
- nome `Mandate Demo Asset`, símbolo `MDA`, decimais `0`;
- supply 1000, allowance 400, cap individual 200.

Com decimais 0, as quantidades são unidades inteiras e não há conversão. O teste usa `live_until` = L + 50 000, limitado pelo TTL máximo da rede. O OpenZeppelin recusa `live_until` acima de `max_live_until_ledger` ou no passado com valor > 0 (#102).

## 3. Funções por contrato

As assinaturas omitem `env`. A coluna "Autorização" diz quem precisa assinar.

### 3.1 MandateGate

| Função | Autorização | Efeito / erros |
|---|---|---|
| `issue(id: u32, m: Mandate)` | `m.principal` **e** `config.issuer` | Cria `Grant(id)` e `State(id)`. Erros: `InvalidMandate` #16 (cap ≤ 0, expires < agora, principal = payee, agente = token/Executor/Gate), `AlreadyIssued` #15, `StateExists` #17. Estende o TTL de Grant, State e instância até `min(expires − agora + 17 280, max_ttl)`. |
| `revoke(id: u32)` | `principal` do Grant | Terminal e idempotente. Erros: `UnknownMandate` #7, `NoState` #8. |
| `stage(id, from, to, amount: i128, corr: u64)` | o Executor configurado (invoker) | **Não é ação de usuário.** Só o Executor chama. Sobrescreve `Ctx(from, to)`. Erros: `InvalidAmount` #13, `PairMismatch` #9, #7, #8. |
| `transferred(from: AccountSnapshot, to: AccountSnapshot, amount, kind: TransferKind, token)` | o token configurado (invoker) | Hook de compliance. Ordem de verificação: token (#1 `WrongToken`), autorização do token, `Delegated` (#2 `UnsupportedKind`), spender = Executor (#3 `WrongSpender`), contexto (#4 `NoContext`, #5 `StaleContext`, #6 `ContextMismatch`), atestação do Executor, mandato (#9, #10 `Revoked`, #11 `Expired`, #12 `CapExceeded`, #14 `Overflow`) e, por último, a autorização do agente. Grava `State{spent, seq+1, last_corr = corr}` e remove o contexto. |
| `created(to: AccountSnapshot, amount, token)` | o token configurado (invoker) | Hook de emissão. #1 se o token não for o configurado, #13 se amount ≤ 0. Não grava nada. |
| `config() -> Config` | nenhuma | Leitura. |
| `grant(id) -> Option<Mandate>` | nenhuma | Leitura. |
| `state(id) -> Option<State>` | nenhuma | Leitura. |
| `ctx(from, to) -> Option<Ctx>` | nenhuma | Leitura. `None` depois de uma execução **bem-sucedida** daquele par: o contexto foi consumido. Depois de uma **rejeição**, o rollback restaura o estado anterior, inclusive um resíduo preexistente (T16); `ctx` pode então ser `Some`. |

Armazenamento:
- `Config`: instance.
- `Grant(u32)` e `State(u32)`: persistent.
- `Ctx(Address, Address)`: temporary.

Grant ausente gera `UnknownMandate`. State ausente com Grant presente gera `NoState`. Nunca há valor padrão.

### 3.2 Executor

| Função | Autorização | Efeito / erros |
|---|---|---|
| `execute(id: u32, from: Address, to: Address, amount: i128) -> u64` | qualquer submissor; o agente autoriza dentro do hook | `corr = prng()`, depois `Gate.stage`, depois atestação `authorize_as_current_contract(Gate.transferred(exec, id, from, to, amount, corr))`, depois `token.transfer_from(self, from, to, amount)`, depois exige `Gate.ctx(from, to) == None`, senão `NotConsumed` #901. Retorna `corr`, igual a `State(id).last_corr`. Sem `try_`: qualquer falha reverte tudo. |

Não exporta mais nenhuma função: sem setter, sem upgrade, sem `x_*`.

### 3.3 RWA Token

| Função | Autorização | Efeito / erros |
|---|---|---|
| `mint(to, amount)` | `issuer` | `amount > 0`, senão #4001. Pelo `RWA::mint`: pausa (#1000), congelamento (#302), identidade de `to` (#1 da identidade), supply, saldo e hook `created`. |
| `approve(owner, spender, amount, live_until_ledger: u32)` | `owner` | `Base::approve`. Zero revoga. #102 para `live_until` inválido. |
| `transfer_from(spender, from, to, amount)` | `spender` | `RWA::transfer_from`: pausa, congelamento, saldo livre (#303), identidade de `from` e `to`, allowance (#101), saldos e hook `transferred(Delegated(spender))`. |
| `balance(owner) -> i128`, `allowance(owner, spender) -> i128`, `total_supply() -> i128` | nenhuma | Leitura. A allowance expirada é lida como 0. |
| `decimals() -> u32`, `name() -> String`, `symbol() -> String` | nenhuma | Leitura. |
| `compliance() -> Address`, `identity_verifier() -> Address`, `issuer() -> Address` | nenhuma | Leitura. |

O token deliberadamente não tem:
- `transfer` direto, `forced_transfer`, `recover_balance` e `burn`;
- pausa e congelamento;
- troca de compliance, identidade ou emissor;
- upgrade.

Sem esses caminhos, toda movimentação passa pelo Executor e chega ao Gate como `Delegated`. Não há alegação de conformidade integral com SEP-41 ou SEP-57 (§7).

Eventos (OpenZeppelin): `Mint`, `Approve`, `Transfer`, `ComplianceSet` e `IdentityVerifierSet` (no construtor).

### 3.4 Demo Identity

Serve só para demonstração. Não faz KYC.

| Função | Autorização | Efeito / erros |
|---|---|---|
| `set_eligible(account, eligible: bool)` | `admin` | `true` grava o registro e estende o TTL até `min(535 680, max_ttl)`, cerca de 31 dias. `false` apaga o registro. Emite `EligibilityChanged { account (topic), eligible }`. |
| `verify_identity(account)` | nenhuma | `IdentityError::NotEligible` #1 se não houver registro. |
| `is_eligible(account) -> bool`, `admin() -> Address` | nenhuma | Leitura. |

Fora do escopo: `recovery_target` e o registro de claims do OpenZeppelin, porque o token não tem recuperação.

## 4. Autorizações assinadas

| Ação | Quem assina | Invocação autorizada (raiz da entrada) |
|---|---|---|
| Movimentação por mandato | agente | `gate.transferred` com args **`(move, token, executor, id, seq, from, to, amount)`**, tipos `(Symbol, Address, Address, u32, u32, Address, Address, i128)`. `seq` = `State(id).seq` atual. É a tupla da TASK-001, sem alteração. |
| Atestação do Executor | Executor (invoker, sem assinatura) | `gate.transferred` com args `(exec, id, from, to, amount, corr)`, tipos `(Symbol, u32, Address, Address, i128, u64)`. Não aparece em `Env::auths`. |
| Emissão do mandato | titular e emissor (duas entradas) | `gate.issue(id, mandate)` |
| Revogação | titular | `gate.revoke(id)` |
| Aprovação | titular | `token.approve(owner, spender, amount, live_until)` |
| Emissão de unidades | emissor | `token.mint(to, amount)` |
| Elegibilidade | admin | `identity.set_eligible(account, eligible)` |
| Criação | deployer | `CreateContractV2HostFn { Address(deployer, salt), Wasm(hash), constructor_args }` |

Três identificadores são independentes (G6):
- `seq`: sequência do mandato, dentro da tupla assinada;
- o nonce da credencial do agente (AddressV2), gerido pelo host;
- `corr`: correlação gerada pelo Executor, atestada e gravada em `last_corr`.

A expiração da assinatura, a validade do mandato e a validade da allowance também são independentes. O agente autoriza o hook; quem submete a transação pode ser outra conta. Uma entrada assinada para outra rede é recusada pela verificação Ed25519 da própria conta (AUTH-13).

## 5. Tipos compartilhados

```text
Mandate { principal: Address, agent: Address, payee: Address, cap: i128, expires: u32 }
State   { spent: i128, seq: u32, revoked: bool, last_corr: u64 }
Ctx     { id: u32, amount: i128, corr: u64, ledger: u32 }
Config  { issuer: Address, token: Address, executor: Address }
AccountSnapshot { address: Address, balance: i128, frozen: i128 }   (OpenZeppelin)
TransferKind = Standard | Delegated(Address) | Forced | Recovery    (OpenZeppelin)
```

`i128` e `u64` devem ser tratados no frontend como `bigint` ou como string decimal.

## 6. Erros

| Contrato | Códigos |
|---|---|
| Gate (`GateError`) | 1 WrongToken · 2 UnsupportedKind · 3 WrongSpender · 4 NoContext · 5 StaleContext · 6 ContextMismatch · 7 UnknownMandate · 8 NoState · 9 PairMismatch · 10 Revoked · 11 Expired · 12 CapExceeded · 13 InvalidAmount · 14 Overflow · 15 AlreadyIssued · 16 InvalidMandate · 17 StateExists · 18 InvalidConfig |
| Executor (`ExecError`) | 901 NotConsumed · 902 WrongWiring |
| Token (`TokenError`) | 4001 InvalidAmount · 4002 InvalidConfig |
| Token (OpenZeppelin, observados) | 101 InsufficientAllowance · 102 InvalidLiveUntilLedger · 302 AddressFrozen · 303 InsufficientFreeTokens · 1000 EnforcedPause |
| Identity (`IdentityError`) | 1 NotEligible |

**Um código de contrato só tem significado junto com o contrato emissor.** O `#1`, por exemplo, é `GateError::WrongToken` quando vem do Gate e `IdentityError::NotEligible` quando vem da identidade. O emissor aparece no `contract_id` do evento de diagnóstico.

Os erros das bibliotecas que constam da spec do token (`RWAError`, `FungibleTokenError`, `PausableError`) não indicam que haja um caminho público capaz de produzir cada um deles. A tabela registra só os observados.

Falhas de autorização são erros do host `Error(Auth, …)` e não têm código de contrato. Numa sub-chamada, chegam à raiz como `Error(Context, InvalidAction)`. O endereço responsável aparece no evento de diagnóstico.

Uma função inexistente gera `Error(WasmVm, MissingValue)` no Wasm e `Error(Context, MissingValue)` no host nativo de teste.

## 7. Diferenças em relação às interfaces preliminares (TASK-004-PLAN §5)

A implementação revisada da TASK-002 prevalece (decisão 1).

| Plano | Implementado | Motivo |
|---|---|---|
| `Gate.__constructor(issuer, token, executor)` | `__constructor(cfg: Config)` | ABI revisada da Fase 2. Mesmos três campos. |
| `Executor.__constructor(token, gate)` | `__constructor(gate)`, com o token lido de `Gate.config()` e verificação `WrongWiring` | Decisão 4. A compatibilidade com Wasm foi confirmada (INIT-01/02 no Wasm). Consequência: ordem obrigatória Gate → Executor. |
| `stage(…, nonce: u64)`, `State.last_nonce` | `stage(…, corr: u64)`, `State.last_corr` | Nomes da Fase 2, mesmo papel. |
| Token `__constructor(issuer, gate, identity, …)` | O segundo parâmetro se chama `compliance` | É o mesmo endereço (o Gate). O nome segue o OpenZeppelin. |
| Identity com `recovery_target` opcional | Ausente | O token não tem recuperação. |
| Eventos `mandate_issued`, `mandate_revoked`, `mandate_executed` | Não implementados no Gate | O Gate revisado não emite eventos. Incluí-los mudaria o código e o custo revisados. Fica como decisão pendente; a interface pode ler o estado pelas views. `eligibility_changed` foi implementado na Identity. |
| `Gate.created` | Implementado | Decisão 6: `RWA::mint` com callback autenticado. |

## 8. Limites desta interface

- Só execução local (testutils do soroban-sdk 28.0.0, host 28.0.2), com contratos nativos e com os Wasm reais. Não houve Testnet, RPC, simulação nem taxa paga.
- As contas dos testes são contas de contrato Ed25519 (AddressV2). Contas G e carteiras reais não foram validadas.
- A criação no teste passa por um relay (`Launcher`) por limitação do testutils, documentada em `docs/TASK-004-IMPLEMENTATION.md` §4.3. A derivação de endereço e a autorização do deployer são as mesmas da rede.
- Um Executor malicioso no endereço do Executor pode reatestar um resíduo do mesmo ledger (SP-4c). Ainda precisa da assinatura válida do agente para mover fundos. A mitigação é conferir o hash do código (§2.2).
