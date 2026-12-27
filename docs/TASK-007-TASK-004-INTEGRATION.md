# TASK-007 × TASK-004 · Preparação da integração

> **Fase 2 R2 (26/12/2026):** o namespace efetivo tem uma regra única (`pipeline.resolve_namespace`) usada por previsão, criação, derivação e retomada (N-01). O padrão é `v2`, `v1` fica reservado às instâncias de referência do pacote, e cada cenário/repetição usa o seu (`v2-scn-c`, `v2-scn-c-r2`). As menções a `v1` abaixo descrevem a convenção publicada e os manifests históricos.
>
> **Fase 2 R1 (25/12/2026):** o plano passou a usar o conjunto `task-005` (pacote v2, Gate `f7871d1a…`, eventos v1), importado pelo formato oficial com `mt7 artifacts import-package`. O conjunto `task-004` permanece intacto e verificável. Novas instâncias usam o namespace `v2`.
>
> **Atualizado na Fase 2** ([TASK-007-PHASE-2-REPORT.md](TASK-007-PHASE-2-REPORT.md)). Os WASM agora vivem no conjunto versionado `infra/testnet/artifacts/task-004/`, com a ABI extraída dos binários. O passo `verify_executor_instance` foi substituído pela prova `prove_executor_wiring`. O plano tem 65 passos e nenhum comando incompleto; I-01 passou a significar só "fontes ausentes para o rebuild". O restante deste documento registra a preparação.

Data: 24/12/2026. Branch `feat/task-007-testnet-infrastructure`, base `97a9c6a`, sem commit.

**Fontes**, lidas na árvore principal só para leitura, como autorizado:

- `docs/TASK-004-CONTRACT-INTERFACES.md`;
- `docs/TASK-004-IMPLEMENTATION.md`;
- `evidence/task-004/artifacts.txt`;
- `evidence/task-004/spec/*.json`;
- `evidence/task-004/wasm/*.wasm`, apenas hash e interface, sobre cópias no scratchpad.

Nada foi alterado na árvore do Claude A. A TASK-004 está **em revisão independente** (Codex A), então tudo o que vem dela é tratado como *candidato*.

## 1. Reconciliação com a ABI implementada

| Item | TASK-007 antes | ABI TASK-004 (implementada) | Situação |
| --- | --- | --- | --- |
| Ordem | Identity → Gate → Executor → Token | idem, obrigatória (Executor antes do Gate dá `Error(Storage, MissingValue)`) | igual |
| Salt | `SHA-256("mt7\|<run_id>\|<papel>")` | `SHA-256("mandate:testnet:v1:<componente>")` | **alinhado à TASK-004**; o namespace `v1` versiona a implantação |
| Endereço | `HashIdPreimage::ContractId` (deployer, salt) | idem | igual; IDs conferidos com a CLI 28.1.0 |
| Identity | construtor pendente | `__constructor(admin: Address)` | `--admin <issuer>` (admin = emissor, convenção dos testes ID-01) |
| Gate | construtor pendente | `__constructor(cfg: Config{issuer, token, executor})` | `--cfg '{"issuer":…,"token":T_previsto,"executor":E_previsto}'` |
| Executor | `__constructor(gate)` | idem; `WrongWiring` #902 | igual |
| Token | construtor pendente | `__constructor(issuer, compliance, identity, decimals, name, symbol)` | `compliance` = Gate, `identity` = Identity, `0`, `Mandate Demo Asset`, `MDA` |
| Aprovação do Executor | já removida na R1 | não existe (Config imutável) | igual |
| Elegibilidade | 3 passos | `identity.set_eligible(account, true)` pelo admin | holder, Atlas e Vega |
| Emissão | pendente | `token.mint(holder, 1000)` pelo emissor (hook `created`) | concreto |
| Allowance | pendente | `token.approve(holder, E, 400, live_until_ledger)` pelo titular | concreto; `live_until_ledger` é parâmetro de run (P2-ONLINE) |
| Mandatos | pendente | `gate.issue(id, Mandate{principal, agent, payee, cap, expires})`, titular **e** emissor | concreto; dupla autorização pela CLI a confirmar (I-02) |
| Leituras | pendente | `config`, `grant`, `state`, `ctx`, `balance`, `allowance`, `total_supply`, `decimals`, `compliance`, `identity_verifier`, `issuer`, `is_eligible`, `admin` | 15 leituras `--send=no` com `expect_json` |
| Executor (leitura) | — | sem view; `ExKey::Gate/Token` na instância | passo bloqueado (I-03); fiação garantida pelo construtor e pelo hash |
| Erros | pendente | Gate #1–18, Executor #901/902, Token #4001/4002 + OpenZeppelin, Identity #1 | `infra/testnet/error-map.v1.json`, padrão de `evidence validate` e `feed build` |

### Conferência dos salts e da derivação

O rótulo é `mandate:testnet:<namespace>:<componente>` e o salt é o SHA-256 do rótulo em UTF-8. Para `v1`:

| Componente | Salt da TASK-004 | `mt7` |
| --- | --- | --- |
| identity | `378959a775ac0e32333ee7fc4df5edbc8dbcebb9126440fd2a4693aa918d3532` | idêntico |
| gate | `7914230f3c2238227dfcedd783cbf4b9218c9513418cfe126e6317ce2aca338d` | idêntico |
| executor | `daeb27fadbf06a6bdce04a92b381f42fc10629e64db55df648f326b214a48c91` | idêntico |
| rwa-token | `54765086577ea064cd73e8b5e297004533a9a28efb61135bbd95433bbd12bbd5` | idêntico |

A derivação foi conferida com `stellar contract id wasm` (CLI 28.1.0, offline, config temporária) para os quatro salts, com a conta pública zero. Os quatro IDs coincidem. O endereço real depende do deployer público, ainda não definido: `mt7 deploy predict --run-id R --deployer-address G… [--salt-namespace v2-…]` (padrão do plano: `v2`).

**Isolamento (D-05) e namespace.** Com rótulos fixos, o mesmo deployer e o mesmo namespace produzem os mesmos endereços: um segundo deploy colide, e isso é uma proteção. Cada conjunto isolado de instâncias usa um namespace próprio, por exemplo `v2-scn-b` ou `v2-scn-c` por cenário (`v1-*` na convenção original), como prevê a TASK-004 ("versione o rótulo"). O namespace e os parâmetros ficam fixos no manifesto, e uma retomada que tente mudá-los é recusada.

## 2. Validação dos quatro hashes WASM

| Artefato | Bytes | SHA-256 | Documento | `artifacts.txt` | Recalculado |
| --- | ---: | --- | :-: | :-: | :-: |
| `mandate_gate.wasm` | 13 712 | `fb237fa9…ed7d` | ✓ | ✓ | ✓ |
| `executor.wasm` | 3 473 | `ceee1960…6c1f` | ✓ | ✓ | ✓ |
| `rwa_token.wasm` | 12 218 | `60b45ce3…edc3` | ✓ | ✓ | ✓ |
| `demo_identity.wasm` | 2 202 | `16d7c3a9…0917` | ✓ | ✓ | ✓ |

No pipeline, a validação tem quatro camadas:

1. `register_artifacts` registra os bytes **testados** (`evidence/task-004/wasm/`);
2. `check_expected_artifacts` exige SHA-256 e tamanho iguais aos publicados (`contracts.<papel>.expected`, status `candidate`);
3. `rebuild_wasm` mais `compare_rebuild` fazem uma recompilação offline e `--locked` no diretório do run, que precisa reproduzir os bytes registrados;
4. `upload` exige o hash devolvido igual ao registrado, e `fetch` mais `compare` exigem os bytes on-chain iguais.

O preflight também compara os artefatos declarados com os hashes esperados.

`check_interfaces` foi confirmado com os WASM reais: `stellar contract info interface --wasm … --output json` imprime a linha `ℹ️ Loading contract spec…` em **stderr** e um único JSON em stdout. O parser tolera essa linha (formato observado). Construtores extraídos: `[admin]`, `[cfg]`, `[gate]` e `[issuer, compliance, identity, decimals, name, symbol]`.

**Ensaio integrado offline** numa cópia descartável, com os quatro WASM reais e o plano sem I-01 só nos passos de artefato. Passaram: register, verify, check_expected, inspect ×4 e check_interfaces. O run parou bloqueado em `rebuild_wasm` (I-01, o workspace ainda não está neste branch), com o manifesto consistente.

**Atenção (E-01).** Se os eventos `mandate_issued`, `mandate_revoked` e `mandate_executed` forem incluídos no Gate, como o coordenador recomenda, o hash do `mandate_gate.wasm` muda. Talvez mude também o de outros artefatos, se a interface compartilhada mudar. Por isso, os uploads ficam bloqueados por R-04 e E-01, e os hashes esperados precisam ser atualizados nessa ocasião.

## 3. Sequência de bootstrap (62 passos)

```
artefatos   register ─► verify ─► check_expected ─► inspect ×4 ─► check_interfaces ─► rebuild ─► compare_rebuild
endereços   derive_contract_ids (deployer público + rótulos) ─► confirm_deployer ─► address_{issuer,holder,nova,ember,atlas_fund,vega_fund,relayer}
upload ×4   (hash devolvido = registrado)                                         [I-01, R-04, E-01]
Identity    deploy(--admin issuer) ─► record ─► fetch ─► compare
Gate        deploy(--cfg {issuer, T previsto, E previsto}) ─► record ─► fetch ─► compare
Executor    deploy(--gate G) [WrongWiring] ─► record ─► fetch ─► compare
Token       deploy(--issuer, --compliance G, --identity I, 0, "Mandate Demo Asset", MDA) ─► record ─► fetch ─► compare
fiação      gate.config()=(issuer,T,E) · token.compliance()=G · identity_verifier()=I · issuer() · decimals()=0 · identity.admin()=issuer · [Executor: I-03]
bootstrap   set_eligible(holder|atlas|vega) ─► mint(holder,1000) ─► approve(holder,E,400,live_until) [P2-ONLINE] ─► issue(1,Nova) ─► issue(2,Ember) [I-02, P2-ONLINE]
estado      balance=1000 · total_supply=1000 · allowance=400 · is_eligible ×3 · state(1|2)={0,0,false,0} · ctx(holder,atlas)=None
```

Do plano da fase 1 (31 passos), passando pela R1 (41), ao plano atual (62), mudou isto:

- o build deixou de ser a fonte dos bytes implantados e virou só verificação de reprodutibilidade;
- entraram a conferência de hashes esperados e sete passos de endereços públicos (incluindo o relayer);
- os construtores passaram a ser comandos completos;
- a fiação ganhou seis leituras com valor esperado, mais a do Executor (bloqueada), e a verificação final ganhou nove.

Composição atual: 27 passos locais, 20 de leitura (15 `invoke --send=no`, 4 `fetch` e o do Executor) e 15 de escrita.

Comando incompleto, só um: `verify_executor_instance`.

## 4. Decisões aplicadas nesta preparação

- **D-03 (decidido pelo coordenador): relayer.** Nova e Ember só assinam suas entradas de autorização (`move`). Uma conta descartável `mt7-relayer` submete e paga. O Executor continua spender compartilhado e o Gate aplica o mandato. A TASK-004 confirma a compatibilidade conceitual: "o agente autoriza o hook; quem submete a transação pode ser outra conta". Agora são 8 identidades planejadas, nenhuma criada.
- **D-10 (decidido): toolchain fixado.** A TASK-004 já traz `rust-toolchain.toml` (1.100.1) e o `Cargo.lock` preservado (218 pacotes externos idênticos). O preflight passa a conferir o pino quando o arquivo existir. Neste worktree ele ainda não existe e só chega com I-01.
- **Eventos (E-01):** a decisão está pendente da revisão do Codex A, e o impacto está registrado acima. A TASK-007 não depende dos eventos: o feed se baseia em leituras de estado e no resultado terminal das transações.
- **Custo do `issue` (~36 M stroops, 3,6 XLM, estimativa local):** fica como premissa de orçamento até a simulação (RR-6). O friendbot de Testnet cobre esse valor com folga. A política de TTL não foi alterada.

## 5. Novos bloqueios de integração

| ID | O que falta | Afeta |
| --- | --- | --- |
| I-01 | Integrar a TASK-004 a este branch (workspace, `evidence/task-004/wasm`, `rust-toolchain.toml`) | artefatos, rebuild, uploads, preflight `contracts_built` |
| I-02 | Assinatura de entradas de autorização **não-source** pela CLI: `issue` (titular + emissor) e `execute` (agente, com o relayer como fonte). A TASK-004 validou só contas de contrato Ed25519 (A-05) | `issue_mandate_*`, cenários |
| I-03 | Confirmar, na primeira simulação: struct como JSON (`--cfg`, `--m`), nomes snake_case (`--live_until_ledger`), forma JSON dos retornos (i128 como string), leitura da instância do Executor (`--key-xdr`) | deploy do Gate, approve, issue, leituras |
| R-04 | Revisão independente da TASK-004 (Codex A) | uploads; hashes `candidate` |
| E-01 | Decisão sobre os eventos do Gate (muda o hash) | uploads; hashes esperados |
| P2-ONLINE | Parâmetros que dependem do ledger atual: `live_until_ledger` (L + 50 000, ≤ TTL máximo) e `mandate_expires` | approve e issue |

Esses bloqueios se somam aos já existentes: `P2-IDENTITIES` e a autorização de rede.

## 6. Correspondência com os cenários A–G

| Operação abstrata | Chamada real |
| --- | --- |
| `agent_transfer` | `executor.execute(id, holder, payee, amount)`, submetida pelo relayer, com o agente assinando `gate.transferred(move, token, executor, id, seq, from, to, amount)`, onde `seq = State(id).seq` |
| `presign_order` | a mesma entrada assinada antecipadamente, com `signature_expiration_ledger` |
| `submit_presigned` | `execute` com a entrada pré-assinada |
| `revoke_mandate` | `gate.revoke(id)` pelo titular, terminal e idempotente |
| `set_allowance` | `token.approve(holder, E, amount, live_until)` (zero revoga) |
| `set_eligibility` | `identity.set_eligible(account, bool)` pelo admin |

Categorias por código (`error-map.v1.json`): `Revoked` #10 → `mandate_revoked`; `CapExceeded` #12 → `cap_exceeded`; `PairMismatch` #9 → `recipient_out_of_scope`; Identity `NotEligible` #1 → `recipient_ineligible`, só com a elegibilidade do titular comprovada; Token #101 → `allowance_insufficient`. A ordem de verificação do Gate (mandato antes da autorização do agente) é compatível com a regra de violação única dos cenários.

As jornadas da TASK-004 coincidem com o modelo da TASK-007: controle 800 / 200 / 200 com consumo 100/100 e sequência 2/2; revogação 850 / 150 / 250 com 100/50 e 2/1.

O cenário A continua dependendo de A-07, porque a TASK-004 não tem baseline sem Gate.

## 7. Verificações desta etapa

- `tests/testnet/run.sh`: **230 testes OK** em Python 3.14.2 e 3.9.6 (20 novos em `test_integration_task004.py` e `test_preflight.py`).
- `mt7 deploy predict`: os quatro salts são idênticos aos da TASK-004, e os IDs são idênticos aos da CLI 28.1.0.
- Os hashes WASM conferem nas três fontes; as interfaces reais foram extraídas offline.
- O ensaio integrado offline (§2) passou nos 8 passos de artefato e interface.
- Nada foi executado na rede, nenhuma identidade ou chave foi criada, nada mudou na árvore do Claude A e não houve commit.
