# Mandate | Signed authorization experiment

Local Soroban host test follow-up, 22 December 2026. This is a standalone test crate. It includes all ten original mock-based tests and six new tests using signed Soroban authorization entries. The separate browser simulator in `web/` runs without a wallet. Its only change to the original contract file is the registration of a new test module.

## Reproduce

Run from this folder using Rust and Cargo (tested with Rust 1.100.1). The initial build may download dependencies. No account, CLI network profile, wallet, seed, or fee is required.

    cargo test --locked --lib -- --test-threads=1
    cargo test --locked --lib signed:: -- --nocapture --test-threads=1

The second command runs only the signed cases. Compare the outputs with results.txt. No private key is saved. All signing keys are generated locally in memory and discarded at the end of the tests.

## Try the simulator

Run `python3 -m http.server 8080 --bind 127.0.0.1 --directory web` from the repository root and open http://127.0.0.1:8080. Transfer 50 with each agent, revoke Ember, retry Ember and then send another 50 with Nova. The final balance should be 850. Reset and repeat without revoking to see 800. The report is a recorded Rust run. The simulator does not execute contracts or produce signed orders.

## What changed

The original tests used SDK MockAuth. The new fixture uses four isolated single-key test contract accounts for the holder, issuer, Nova and Ember. They sign XDR SorobanAuthorizationWithAddress payloads using Ed25519. The SDK host is supplied AddressV2 credentials via set_auths. Each test account verifies the host-provided payload with the Soroban Ed25519 verifier. The fixture uses a local network ID. Keys are random on each run.

The holder and issuer authorize Gate.issue. The holder authorizes Gate.revoke. An agent authorizes Gate.transferred, with the custom arguments move, token, shared router, mandate ID, per-mandate sequence, holder, recipient and amount. These statements concern the authorized invocation. They do not establish who submitted an outer transaction, which AI model was involved, or a legal identity.

## Main experiment

Both actors first transfer 50 each from a starting balance of 1,000 with a shared 400 allowance. Ember signs an additional 50 before the holder chooses whether to revoke. Nova attempts another 50 after Ember's pending request is presented.

| Branch | Ember's pending order | Nova's new order | Final balance | Remaining allowance |
| --- | --- | --- | ---: | ---: |
| Control | Accepted | Accepted | 800 | 200 |
| Holder revoked Ember | Rejected | Accepted | 850 | 250 |

The branches use fresh fixtures with equivalent conditions. A failed call must leave both balances, allowance, per-mandate consumption and sequence unchanged, without a pending slot. The fixture also tests missing approval by either party, missing or incorrect agent, invalid signature, changed amount, replay of a consumed entry, stale sequence with fresh signature and expired authorization. The negative assertions check rejection and state, not a specific error code.

## Limits and next experiment

This code is test-only and cannot be deployed as supplied. It uses OpenZeppelin stellar-tokens 0.8.0 RWA::transfer_from and Soroban SDK 28.0.0, a minimal token facade, a fixed custom router and a directly installed issuer gate. Balances, allowance, eligibility and wiring are seeded by the test. There is no external gateway, live AI, Testnet execution or integration with a full compliance dispatcher. The issuer participates in granting, while the holder alone revokes. No issuer-only revocation is implemented.

Staging relies on the fixed router calling stage and transfer in order and propagating errors. The pending slot is ordinary instance storage. A router that can stage and exit or swallow errors has not been validated. The tests do not establish safety under a compromised intermediary. Test a separate integration with independent review, typed errors, exact invocation trees, real initialization, distinct Testnet accounts, a baseline without the gate, rollback, and verifiable transaction evidence before claiming network behavior.

Public references

- https://developers.stellar.org/docs/learn/fundamentals/contract-development/authorization
- https://developers.stellar.org/docs/build/guides/testing/test-contract-auth
- https://github.com/stellar/stellar-protocol/blob/master/ecosystem/sep-0057.md
