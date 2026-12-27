# Mandate | Signed authorization experiment

This repository holds a local Soroban host experiment. TASK-001 (22 December 2026, commit `97a9c6a`) added signed authorization entries. TASK-002 Phase 2 (24 December 2026) replaced the fixed router and the global pending slot with the A9-H design: an issuer-controlled Executor and a Gate that verifies the Executor's attestation. Nothing is deployed. There is no Testnet evidence. The browser simulator in `web/` is unchanged.

## Reproduce

Run this from the repository root with Rust and Cargo (tested with Rust 1.100.1). The first build may download dependencies. You do not need an account, a network profile, a wallet, a seed or a fee.

    ./scripts/reproduce-task-002.sh

The script runs each `cargo` command without a pipe and checks its exit status. It stops with a non-zero status on any failure. It also checks that earlier evidence files are unchanged. It writes sanitized logs and `results.txt` to `evidence/task-002-phase2/`. Individual commands:

    cargo build --locked --lib                                        # definitive contracts only (no_std, no test code)
    cargo test --locked --lib -- --test-threads=1                     # 50 tests
    cargo test --locked --lib signed:: -- --nocapture --test-threads=1 # the 6 signed TASK-001 cases
    cargo test --locked --lib phase2:: -- --nocapture --test-threads=1 # TASK-002 Phase 2 evidence (34)

`results.txt` at the root is the TASK-001 output at `97a9c6a`. It is kept as historical evidence. No private key is saved: all signing keys are generated in memory and discarded.

## Layout

| Path | What it is |
| --- | --- |
| `src/gate.rs` | Definitive Gate: mandate policy installed as the RWA token's compliance hook |
| `src/executor.rs` | Definitive Executor: the only spender. It exports only `__constructor(gate)` and `execute` |
| `src/fixtures.rs` | Test-only token facade over OpenZeppelin `RWA` and an identity fixture |
| `src/tests.rs`, `src/signed.rs` | The 16 TASK-001 scenarios, ported from Router to Executor |
| `src/phase2/` | Test-only material: baselines (A0 = `97a9c6a`, A3+A9 without attestation), a defective/malicious Executor, and tests T03–T19 |
| `spikes/task-002-a9h/` | Phase 1C spike, preserved unchanged as historical evidence |
| `docs/` | Design, addendum, spike report and the Phase 2 report (`TASK-002-PHASE2-REPORT.md`) |

## How a transfer is authorized

`Executor.execute(id, from, to, amount)` runs these steps:

1. Stages a context in the Gate.
2. Attests that exact context with `authorize_as_current_contract`. The attestation is valid only for the Executor's next sub-call.
3. Calls the token's `transfer_from`.
4. Requires that the Gate's hook consumed the context.

Inside the hook, the Gate checks:
- the token;
- the spender;
- the staged context (same ledger, same amount);
- the Executor's attestation;
- the mandate (revocation, expiry, checked cap and sequence);
- the agent's own signature over the TASK-001 tuple `(move, token, spender, id, seq, from, to, amount)`.

There are no `try_` calls, so any failure reverts the whole invocation. Mandate terms and state are persistent per mandate. A missing record is an error and never a default. Revocation is terminal. Initialization uses a precomputed Executor address and constructors, with no open `init`.

## TASK-001 main experiment (unchanged results)

| Branch | Ember's pending order | Nova's new order | Final balance | Remaining allowance |
| --- | --- | --- | ---: | ---: |
| Control | Accepted | Accepted | 800 | 200 |
| Holder revoked Ember | Rejected | Accepted | 850 | 250 |

## Try the simulator

Run `python3 -m http.server 8080 --bind 127.0.0.1 --directory web` from the repository root and open http://127.0.0.1:8080. The simulator replays a recorded Rust run. It does not execute contracts and does not produce signed orders.

## Limits

- This is local host execution only: native test contracts, the soroban-sdk 28.0.0 testutils, soroban-env-host 28.0.2 and stellar-tokens 0.8.0.
- No Wasm build: the SDK requires `stellar contract build`, and the two contracts would need separate crates.
- No Testnet run: archival and restoration are observed only as testutils behaves.
- Same-ledger behaviour is modelled as consecutive top-level invocations.
- A malicious contract at the Executor's address could attest a leftover context in the same ledger. It still needs the agent's valid signature to move funds. This is a stated trust assumption: the Executor is minimal and has no upgrade path, and its code hash must be verified after any deployment.
- The Gate rejects forced and recovery transfers. A compliance dispatcher is out of scope.
- Costs are relative comparisons only.

See `docs/TASK-002-PHASE2-REPORT.md` for the full matrix, the residual risks and the errata to the spike.

Public references

- https://developers.stellar.org/docs/learn/fundamentals/contract-development/authorization
- https://developers.stellar.org/docs/build/guides/testing/test-contract-auth
- https://github.com/stellar/stellar-protocol/blob/master/ecosystem/sep-0057.md
