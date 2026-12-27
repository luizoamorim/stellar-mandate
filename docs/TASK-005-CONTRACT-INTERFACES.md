# TASK-005: Interfaces dos contratos Mandate, v2

Estado: **v2 aprovada para integração local** (PASS, revisão de 25/12/2026; `SHA256SUMS` `3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c`). O pacote **não foi alterado** na remediação R1. As regras de consumo (§2.2) foram precisadas em R1. A v2 é a v1 (TASK-004) acrescida dos três eventos do Gate.

Fontes de verdade:
- **Pacote:** `dist/mandate-interfaces/v2/` (wasm, `spec/*.json`, `spec/*.rs`, `abi/*.abi`, `manifest.json`, `SHA256SUMS`).
- **Código:** `crates/mandate-interfaces/src/lib.rs`.
- **Funções, tipos, autorizações, implantação e erros:** iguais à v1. Ver `docs/TASK-004-CONTRACT-INTERFACES.md`, com as correções W-05.

Nada foi implantado nem validado em rede.

## 1. O que muda da v1 para a v2

| Item | v1 (TASK-004) | v2 (TASK-005) |
|---|---|---|
| `mandate_gate.wasm` | `fb237fa9…ed7d`, 13 712 B | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84`, 15 174 B |
| `executor.wasm` | `ceee1960…6c1f`, 3 473 B | igual |
| `rwa_token.wasm` | `60b45ce3…edc3`, 12 218 B | igual |
| `demo_identity.wasm` | `16d7c3a9…0917`, 2 202 B | igual |
| ABI do Gate | 17 entradas | 20 entradas: + `MandateIssued`, `MandateRevoked`, `MandateExecuted` (`evidence/task-005-r1/abi-v1-to-v2.diff`, idêntico ao histórico `evidence/task-005/abi-v1-to-v2.diff`) |
| Funções, tipos e erros | — | sem mudança |
| Endereços e salts | — | sem mudança: dependem do deployer e da rede, não do código |

Os endereços são os mesmos, mas a v1 e a v2 **não são intercambiáveis num mesmo endereço**. O Gate e o Executor não têm upgrade. Para implantar a v2, crie as instâncias a partir dos artefatos v2 e confira o hash do código de cada uma (RR-2).

## 2. Eventos do Gate

Os eventos são declarados em `mandate_interfaces` com `#[contractevent]` (`data_format = map`). Emissor: **somente** o contrato MandateGate. Tipo: `ContractEventType::Contract`.

```text
event MandateIssued   topics [mandate_issued]   params [id: u32 @topic, v: u32 @data, expires: u32 @data]                  data map
event MandateRevoked  topics [mandate_revoked]  params [id: u32 @topic, v: u32 @data, seq: u32 @data]                      data map
event MandateExecuted topics [mandate_executed] params [id: u32 @topic, v: u32 @data, seq_after: u32 @data, amount: i128 @data] data map
```

Codificação XDR observada nos testes:
- **Tópicos:** `[ScVal::Symbol(<nome>), ScVal::U32(id)]`, exatamente 2.
- **Dados:** `ScVal::Map`, com chaves `Symbol` em ordem lexicográfica:
  - issued: `expires`, `v`;
  - revoked: `seq`, `v`;
  - executed: `amount`, `seq_after`, `v`.
- **Tipos:** `amount` é `ScVal::I128`. Os demais campos são `ScVal::U32`.

| Evento | Momento | Semântica dos campos |
|---|---|---|
| `mandate_issued` | Depois de criar Grant e State e de estender os TTLs, no `issue` | `expires`: último ledger válido do mandato |
| `mandate_revoked` | Só na transição `false → true`. A revogação repetida é Ok e **não** emite. | `seq`: sequência do mandato no momento da revogação |
| `mandate_executed` | No hook `transferred`, depois da autorização do agente e da gravação de State, **antes** do `transfer` do token na mesma transação | `seq_after`: nova `State.seq`, começando em 1. `amount`: unidades movidas |

### 2.1 Versionamento do esquema

- `v` = `EVENT_SCHEMA_V` = 1 em todos os três eventos.
- Os nomes dos eventos e a posição do `id` nos tópicos são estáveis.
- Remover ou renomear um campo, ou mudar sua semântica, **incrementa `v`**.
- Acrescentar campo também incrementa `v`; o leitor deve rejeitar uma versão desconhecida.
- Uma nova versão do pacote (`v3`, …) acompanha qualquer mudança de evento ou ABI.

### 2.2 Indexação e conciliação

| Regra | Observação |
|---|---|
| Contar só eventos de transações bem-sucedidas | Eventos de chamadas falhas (SP-8a, SP-8b) aparecem só como diagnóstico. Não são emitidos e não contam. |
| Vincular | Aceitar só a rede esperada e o endereço **exato** do Gate, de tipo `Contract`. Ignorar eventos idênticos vindos de outro contrato ou de outra rede (SCH-02, EV-10). |
| Validar | Aceitar só `v = 1` (`SUPPORTED_EVENT_V`), com os tópicos, chaves e tipos exatos de cada evento. Versão ou forma desconhecida → rejeitar e registrar (SCH-01). |
| Deduplicar | **Por evento**, nunca por transação: (rede, contrato exato, hash da transação, índice original do evento na transação). O índice conta todos os eventos de contrato da transação, inclusive os do token (EV-07). A mesma chave com conteúdo diferente é inconsistência. |
| Conciliar | Contra `grant(id)` e `state(id)`, na ordem do cursor: um `mandate_issued` primeiro, com `expires` = `Grant.expires`; `seq_after` = 1, 2, … sem lacunas, com o último = `State.seq`; soma de `amount` = `State.spent`; no máximo um `mandate_revoked`, com `seq` = execuções anteriores, terminal (nada depois) e presente ⇔ `State.revoked` (SCH-03). |
| Paginar e retomar | Cursor (ledger, ordem da transação, índice). Páginas podem dividir uma transação. Sobreposição e reenvio devem ser idempotentes. Retomar pelo checkpoint persistido (EV-07, EV-10). |
| Limite | O indexador dos testes é de laboratório: sem persistência, sem RPC, sem tratamento de reorganização, com hash de transação de laboratório. A persistência operacional e o consumo em rede pertencem à TASK-007. Requisitos encaminhados em `docs/TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md` (F-03). |
| Partes | Agente, titular e destinatário não constam do evento. Leia-os com `grant(id)` quando necessário. |
| Inteiros | `i128` e `u64` como `bigint` ou string decimal. |
| Privacidade | O `id` é público e liga ao Grant. Correlação não é anonimato. |

Eventos não alterados:
- token: `mint {to @topic, amount}`, `approve {owner @topic, spender @topic, amount, live_until_ledger}`, `transfer {from @topic, to @topic, amount}` (`single-value`), `compliance_set`, `identity_verifier_set`;
- identidade: `eligibility_changed {account @topic, eligible}`.

O hook `created` não emite evento.

## 3. Elegibilidade × autorização delegada (comportamento de interface)

| Pergunta | Resposta (IND-01 a IND-12) |
|---|---|
| Ter as partes elegíveis autoriza uma movimentação? | Não. É preciso mandato, assinatura do agente, atestação do Executor e allowance. |
| Uma assinatura válida do agente supera a inelegibilidade? | Não. Gera `Identity(#1)` e não consome `seq`. A mesma entrada volta a valer quando a elegibilidade é restaurada. |
| O agente precisa ser elegível? | Não. O agente não é parte do token. |
| Titular inelegível pode revogar ou emitir mandato? | Sim, as duas coisas. A elegibilidade só restringe movimentações de tokens. |
| O admin ou emissor pode mover fundos, revogar ou emitir mandato sozinho? | Não: `Auth(nova)` e `Auth(holder)`. O próprio `mint` do emissor está sujeito à identidade. |
| `set_eligible` mexe no mandato? | Não. Não altera Grant, State nem allowance, e não estende o TTL do mandato. Emite só `eligibility_changed`. |
| Revogar mexe na elegibilidade? | Não. E remover elegibilidade não revoga. |
| Transferência direta? | Não existe no token (`MissingValue`). Standard, Forced e Recovery são rejeitados pelo Gate (`UnsupportedKind`). |
| Outro spender? | `WrongSpender`, mesmo com allowance própria e partes elegíveis. |

Ordem de verificação relevante para mensagens de erro:
- O **token** verifica pausa, congelamento, saldo livre, identidade das partes e **allowance** antes de chamar o hook.
- O **Gate** verifica token, spender, contexto, atestação, mandato (revogação, prazo, **cap**, overflow) e, por último, a **assinatura do agente**.
- Consequência: com a allowance esgotada, o erro é `#101`. Num mandato já no cap, uma sequência antiga dá `CapExceeded`, não `Auth`.

## 4. Cenário de referência S5

Titular único, total_supply 1000 MDA (decimais 0), allowance 400 ao Executor, mandatos Nova (id 1) e Ember (id 2) com cap 200 cada.

Resultado final (R1-01, só do fluxo confirmado real, bootstrap incluído):
- titular 600, destinatário 400, supply 1000;
- spent 200/200/0 (ids 1, 2, 3), seq 2/2/0, id 2 revogado;
- 8 eventos do Gate: 3 issued (dois do bootstrap, mais o id 3), 4 executed e 1 revoked, conciliados com Grant e State;
- nenhum evento nas negativas de cap e de allowance;
- depois de repor 30 de allowance, o id 2 dá `Revoked` e o id 1 dá `CapExceeded`.

Ordem dos limites:
- com allowance restante, o limite ativo é o **cap** (`CapExceeded`);
- com a allowance esgotada, é a **allowance** (`#101`).

## 5. Verificação recomendada ao consumir o pacote

```bash
cd dist/mandate-interfaces/v2 && shasum -a 256 -c SHA256SUMS
python3 -I -m json.tool spec/mandate_gate.json > /dev/null
```

1. Conferir o `manifest.json`: versão `v2`, tarefa TASK-005, hashes e tamanhos, funções, erros, eventos, ordem de implantação e salts.
2. Gerar clientes localmente a partir de `wasm/*.wasm`, se preferir: `stellar contract info interface --wasm … --output rust 2> log`. Saída igual a `spec/*.rs`.
3. Antes de habilitar uso numa rede, conferir na própria rede:
   - o hash do código instalado em cada endereço;
   - `gate.config()`;
   - `token.compliance()`, `identity_verifier()`, `issuer()`;
   - `identity.admin()`.
