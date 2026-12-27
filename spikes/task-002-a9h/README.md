# Spike TASK-002 Fase 1C — A9-H vs A3+A9

Crate experimental isolado. Não é a implementação da Fase 2. Os contratos e testes da raiz (`../../src`) não são usados nem alterados.

## Reproduzir

```
./run-spike.sh          # cargo test --locked --lib -- --nocapture --test-threads=1, e regrava results.txt
```

- O `Cargo.lock` é a cópia do lock da raiz. A única diferença é o nome do pacote (`mandate-spike-a9h`).
- Versões fixadas: soroban-sdk 28.0.0, soroban-env-host 28.0.2, stellar-tokens 0.8.0.
- Testado com Rust 1.100.1.
- Rodadas sucessivas produzem `results.txt` idêntico, exceto pela linha de tempo. As chaves Ed25519 são aleatórias, mas não aparecem na saída.

## Conteúdo

| Arquivo | O que contém |
|---|---|
| `src/lib.rs` | Gate (`Config.attest`: `true` = A9-H, `false` = A3+A9), Executor, fachada OZ RWA e Identity. Os métodos `x_*` do Executor existem **só no spike** e modelam um Executor defeituoso ou malicioso. |
| `src/spike.rs` | SP-1 a SP-6 e os testes de condições do parecer (`c_*`). Holder, emissor e agentes usam autorização real (contas Ed25519 com AddressV2). O Executor usa autorização real de invoker. Não há `mock_auths` nem `mock_all_auths`. |
| `results.txt` | Evidência registrada. Prefixos: `ROW` (caso e causa), `EVID` (observação), `COST` (recursos), `CALL` (sequência de chamadas do host), `TREE` (árvore de autorização). |

## Como a causa de uma rejeição é identificada

O cliente `try_` reduz qualquer erro de host a `Error(Context, InvalidAction)`. Por isso a causa é lida do **primeiro evento de diagnóstico de erro** da invocação. O buffer é reiniciado a cada invocação raiz (verificado empiricamente).

- **Erro de contrato:** atribuído ao contrato que emitiu o evento (Gate, Executor ou token).
- **Erro de autorização:** atribuído pelo endereço no evento `"Unauthorized function call for address"`.

Toda rejeição também exige que o estado observado (saldos, allowance, `State` 1 e 2, contextos) seja idêntico ao estado anterior à chamada.
