# Mandate | Four-contract Soroban implementation (local)

This repository holds the Mandate contracts. They are built to Wasm and tested on the local Soroban host. Nothing is deployed, and there is no Testnet evidence. The browser simulator in `web/` is unchanged.

Project history:
- **TASK-001** (commit `97a9c6a`) added signed authorization entries.
- **TASK-002** replaced the fixed router and its global pending slot with the A9-H design: an issuer-controlled Executor and a Gate that checks the Executor's attestation. The review remediation is in `docs/TASK-002-REMEDIATION.md`.
- **TASK-004** splits A9-H into four independent Wasm contracts. The review remediation (W-01 to W-05) is in `docs/TASK-004-REMEDIATION.md`.
- **TASK-005** adds versioned Gate events (`mandate_issued`, `mandate_revoked`, `mandate_executed`). It shows that issuer-administered eligibility and delegated authorization are independent (`docs/TASK-005-IMPLEMENTATION.md`).

## Reproduce

Run these from the repository root. You need:
- Rust 1.100.1 with the `wasm32v1-none` target;
- stellar-cli 28.1.0;
- a Cargo cache containing the locked dependencies.

You do not need an account, a network profile, a wallet, a seed or a fee.

    ./scripts/reproduce-task-002.sh       # frozen TASK-002 native reference: 51 tests
    ./scripts/build-and-test-task-005.sh  # current tree: Wasm build, packages, native and Wasm suites, TASK-004 rebuild
    ./scripts/run-task-004-on-reconstructed.sh  # complete TASK-004 script on the TASK-004 sources rebuilt by patch -R

The scripts need no Git history: a copy of the tree without `.git` reproduces too. A Git checkout is
identified by its own commit and working-tree state; any other copy is identified by content only.

These scripts:
- compile in a new build root on every run, offline;
- run each command without a pipe and check its exit status;
- hash every test executable invoked;
- check exact evidence counts;
- tie the results to SHA-256 manifests of the sources, executables and tools.

`scripts/build-and-test-task-004.sh` applies to the TASK-004 sources. Those sources can be rebuilt from the current tree with `patch -R` (see `docs/TASK-004-REMEDIATION.md`).

Some documents and evidence files were sanitized for distribution: local paths, names outside the
project and private review file names were replaced by neutral markers. Pinned manifests are kept as
reviewed; a sanitized file is accepted only with the exact SHA-256 that
`integration-tests/expected/sanitization-r3.map` maps from its pinned original. See
`docs/TASK-005-R3-SANITIZATION.md`.

Any failure ends a script with a non-zero status.

Wasm contracts are built only with `stellar contract build --locked`. Useful commands:

    stellar contract build --locked
    cargo test --locked -p integration-tests --lib                  # TASK-002 suite against the extracted contracts (51)
    cargo test --locked -p integration-tests --tests -- ::native    # TASK-004 (27) + TASK-005 (16) = 43 scenarios, native
    cargo test --locked -p integration-tests --tests -- ::wasm      # the same 43 scenarios on the real Wasm artifacts
    cargo test --locked -p integration-tests --test event_schema -- sch03  # separate history test (no mode)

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
| `reference/base-97a9c6a` | Pinned copy of `src/lib.rs` at the base commit, so the TASK-002 script needs no Git history. |
| `spikes/task-002-a9h` | Phase 1C spike, unchanged. |
| `dist/mandate-interfaces/` | Versioned interface packages: `v1` (TASK-004, frozen) and `v2` (TASK-005, current). Each holds Wasm, clean specs, generated clients, canonical ABI, `manifest.json` and `SHA256SUMS`. |
| `evidence/` | Logs, results, artifacts as tested and run manifests, one directory per task or run (`task-002-r1`, `task-004-r1`, `task-005`, `task-005-r1`, `task-005-r3`). Historical evidence is kept as reviewed, apart from the documented sanitization. |
| `docs/` | Design documents and reports. Current: `TASK-005-IMPLEMENTATION.md`, `TASK-005-CONTRACT-INTERFACES.md` and `TASK-005-R3-COMMIT-CANDIDATE.md`. |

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
