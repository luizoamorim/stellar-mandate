# Mandate | Four-contract Soroban implementation (local)

This repository holds the Mandate contracts. They are built to Wasm and tested on the local Soroban host. Nothing is deployed, and there is no Testnet evidence. The browser simulator in `web/` is unchanged.

Project history:
- **TASK-001** (commit `97a9c6a`) added signed authorization entries.
- **TASK-002** replaced the fixed router and its global pending slot with the A9-H design: an issuer-controlled Executor and a Gate that checks the Executor's attestation. The review remediation is in `docs/TASK-002-REMEDIATION.md`.
- **TASK-004** splits A9-H into four independent Wasm contracts.

## Reproduce

Run these from the repository root. You need:
- Rust 1.100.1 with the `wasm32v1-none` target;
- stellar-cli 28.1.0;
- a Cargo cache containing the locked dependencies.

You do not need an account, a network profile, a wallet, a seed or a fee.

    ./scripts/reproduce-task-002.sh       # frozen TASK-002 native reference: 51 tests
    ./scripts/build-and-test-task-004.sh  # Wasm build, ABI check, native and Wasm suites

Both scripts:
- run each command without a pipe and check its exit status;
- check exact evidence counts;
- tie the results to a SHA-256 manifest of the sources.

Any failure ends a script with a non-zero status.

Wasm contracts are built only with `stellar contract build --locked`. Useful commands:

    stellar contract build --locked
    cargo test --locked -p integration-tests --lib                  # TASK-002 suite against the extracted contracts (51)
    cargo test --locked -p integration-tests --tests -- ::native    # TASK-004 scenarios, native (27)
    cargo test --locked -p integration-tests --tests -- ::wasm      # the same scenarios on the real Wasm artifacts (27)

## Layout

| Path | What it is |
| --- | --- |
| `contracts/mandate-gate` | MandateGate. Holds the mandate policy and the RWA compliance hooks (`transferred`, `created`). |
| `contracts/executor` | Executor. It is the only spender and exports only `__constructor(gate)` and `execute`. |
| `contracts/rwa-token` | Token over OpenZeppelin `RWA` and `Base`: issuer mint, owner approve, delegated `transfer_from` only. |
| `contracts/demo-identity` | Demo eligibility set by an administrator. It does no KYC. |
| `crates/mandate-interfaces` | Shared ABI: types, errors, signed-argument encodings, salts and declared clients. |
| `integration-tests` | Harness, native and Wasm scenarios (`tests/`), and the TASK-002 suite ported to the extracted contracts (`src/`). |
| `reference/task-002-native` | The reviewed TASK-002 implementation, frozen before extraction. Standalone crate with `MANIFEST.sha256`. |
| `spikes/task-002-a9h` | Phase 1C spike, unchanged. |
| `evidence/` | Logs, results, Wasm artifacts as tested (`evidence/task-004/wasm`), specs and manifests. |
| `docs/` | Design documents and reports. See `TASK-004-IMPLEMENTATION.md` and `TASK-004-CONTRACT-INTERFACES.md`. |

## How a transfer is authorized

`Executor.execute(id, from, to, amount)` runs these steps:

1. It stages a context in the Gate.
2. It attests that exact context with `authorize_as_current_contract`. The attestation is valid only for the Executor's next sub-call.
3. It calls the token's `transfer_from`.
4. It requires that the Gate's hook consumed the context.

Inside the hook, the Gate checks, in this order:
- the token;
- the spender;
- the staged context (same ledger, same amount);
- the Executor's attestation;
- the mandate;
- the agent's own signature over the TASK-001 tuple `(move, token, spender, id, seq, from, to, amount)`.

There are no `try_` calls, so any failure reverts the whole invocation.

## Deployment order (computed, not executed)

All four addresses are precomputed from the deployer address, a 32-byte salt per contract (SHA-256 of `mandate:testnet:v1:<name>`) and the network id. The order is Identity → Gate → Executor → Token. The Gate must exist before the Executor: the Executor's constructor reads `Gate.config()` and fails with `WrongWiring` unless the Gate names it.

## TASK-001 main experiment (same results on the Wasm artifacts)

| Branch | Ember's pending order | Nova's new order | Final balance | Remaining allowance |
| --- | --- | --- | ---: | ---: |
| Control | Accepted | Accepted | 800 | 200 |
| Holder revoked Ember | Rejected | Accepted | 850 | 250 |

## Try the simulator

Run `python3 -m http.server 8080 --bind 127.0.0.1 --directory web` from the repository root, then open http://127.0.0.1:8080. The simulator replays a recorded Rust run. It does not execute contracts and does not produce signed orders.

## Limits

- **Local only.** Tests run on the soroban-sdk 28.0.0 testutils with soroban-env-host 28.0.2. That covers both the native contracts and the real Wasm artifacts. Nothing was tested on Testnet: no RPC, no simulation, no fees, no restore, and no real wallets or G-accounts.
- **Executor trust.** A malicious contract at the Executor's address could re-attest a leftover context in the same ledger. It would still need the agent's valid signature to move funds. The Executor is minimal and has no upgrade path, but its code hash must be checked at its address after any deployment.
- **Transfer kinds.** The token has no direct, forced or recovery transfer. The Gate rejects every transfer kind other than delegated, and no claim of full SEP-41 or SEP-57 conformance is made.
- **Costs** are relative testutils measurements, not network fees.

`results.txt` at the root holds the TASK-001 output at `97a9c6a`. It is kept as historical evidence. No private key is saved anywhere: all signing keys are generated in memory and discarded.

Public references:

- https://developers.stellar.org/docs/learn/fundamentals/contract-development/authorization
- https://developers.stellar.org/docs/build/guides/testing/test-contract-auth
- https://github.com/stellar/stellar-protocol/blob/master/ecosystem/sep-0057.md
