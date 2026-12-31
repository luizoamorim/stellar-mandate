# Mandate

**Two agents share one allowance. Revoke one mandate and keep the other agent running.**

Created by [@luizoamorim](https://github.com/luizoamorim) for Stellar Hacks Full Orbit. [Original repository](https://github.com/luizoamorim/stellar-mandate)

Mandate is a Stellar prototype for token issuers and treasury developers. Four Soroban contracts let a token check delegated authority at settlement. In the demo, Nova and Ember use the same gateway. The holder revokes Ember’s mandate after Ember prepares a payment. The token rejects that payment, and Nova's next payment succeeds.

> **Project status.** Built for Stellar Hacks Full Orbit. Local tests exercise native contracts and compiled Wasm. The browser simulates both agents without signing or submitting transactions. On Stellar Testnet: 19 confirmed transactions: 4 of 4 contract Wasm modules uploaded (Demo Identity, Mandate Gate, Executor and RWA Token), 4 contract instances created and 11 contract invocations in the selective revocation scenario. According to the demo run record, Ember's earlier order was refused in a simulation against the live Testnet state; it was never submitted and is not a transaction. The control scenario was not run on Testnet; it is a local simulation only. Every hash and ID is listed in [docs/TESTNET-RECEIPTS.md](docs/TESTNET-RECEIPTS.md), confirmed by an internal reviewer (Codex-A), not an external audit. IDs and hashes in examples and fixtures may be synthetic. See [what has been verified](#three-levels-of-execution).

## For Judges

- **Try the interactive demo:** <https://stellar-mandate.vercel.app/>, or run it locally with `node web/tools/build-dist.mjs && node web/tools/serve-dist.mjs` ([how to run](#how-to-run)). The demo is a browser simulation with scripted agents.
- **Verify the on-chain evidence:** four contracts and 19 confirmed Testnet transactions (1 earlier code upload, U1, and 18 in the revocation journey, R3), with explorer links. Read [Level 1 of the Testnet reproduction guide](docs/TESTNET-REPRODUCTION.md#level-1--verify-the-existing-on-chain-evidence) (about 2 minutes, no installation). Live Testnet reads have [time limits](docs/TESTNET-REPRODUCTION.md#time-limits): the allowance expires around 2027-01-01, and contract data and RPC history around 2027-01-05. After that, use the committed record and the offline replay.
- **Reproduce the experiment:**
  - locally, with the tests and the control scenario;
  - on Stellar Testnet, with your own new accounts and contract instances, using [`scripts/testnet-runner/`](scripts/testnet-runner/).

  See [docs/TESTNET-REPRODUCTION.md](docs/TESTNET-REPRODUCTION.md).
- **Understand the trust assumptions:** the [trust model](#trust-model) and the [limitations](#limitations). The refusal of Ember's earlier order happened in a Testnet simulation, not in a ledger transaction.

## The problem

The holder needs to stop an earlier order without interrupting other payments.

A token allowance cannot express that decision. Both agents act through the same spender, so the token sees a single allowance. Setting it to zero stops Nova too. Giving each agent its own spender works, but the holder then manages several allowances and approvals instead of one.

Mandate keeps the single spender and the single allowance. It adds a per-agent policy that the token enforces on every delegated transfer:

- **Mandate.** Each ID names one agent and one payee, with a spending cap, an expiry ledger and a sequence number. The holder and the issuer authorize it together. The holder alone can revoke it, and revocation is permanent.
- **Agent authorization.** The agent authorizes the exact operation: token, spender, mandate ID, sequence, sender, recipient and amount. A changed field, a reused sequence or a revoked mandate makes the transfer fail.
- **Eligibility, kept separate.** An administrator decides which accounts may hold the token. This is independent of delegation. Revoking a mandate changes nobody's eligibility, and changing eligibility revokes no mandate.

## How to run

Use Node.js 20 or newer and a modern browser. We tested with Node.js 24.10.0. The browser simulation needs no package installation, wallet, credentials, RPC endpoint or funds. Run this command from the repository root.

```sh
node web/tools/build-dist.mjs && node web/tools/serve-dist.mjs
```

Open <http://127.0.0.1:8090/> (Portuguese: <http://127.0.0.1:8090/?lang=pt>). The server listens on loopback only. Stop it with Ctrl+C.

1. Click **Run interactive demo**. The seven-step journey plays: Nova and Ember each pay 50 RWA, Ember prepares another 50 RWA order, and the holder revokes Ember's mandate. The prepared order is rejected, and Nova's next payment settles.
2. After the first result, select **Export JSON**. Select **Run the control scenario**.
3. When the first payment finishes, select **Autoplay** or advance the remaining six steps manually. Export again after step 7. Compare the two exports.

The interface labels illustrative units as RWA. The contracts use the demo token MDA with zero decimal places. Both use the same integer amounts.

Both runs start from the same state: the holder has 1,000 RWA, the gateway has a 400 RWA allowance, and each agent has a 200 RWA mandate to pay Atlas Fund.

| Scenario | Ember's prepared order | Nova's next order | Holder | Atlas Fund | Allowance left | Ember spent / sequence |
|---|---|---|---:|---:|---:|---:|
| Holder revokes M-02 | Rejected | Settles | 850 | 150 | 250 | 50 / 1 |
| No revocation (control) | Settles | Settles | 800 | 200 | 200 | 100 / 2 |

The 50 RWA difference is exactly the one rejected payment. Nova's mandate ends at 100 spent and sequence 2 in both runs. The local Soroban tests assert the same seven values on the real contracts ([`integration-tests/tests/journeys.rs`](integration-tests/tests/journeys.rs)).

The agents in the demo are scripted, not live AI. A prepared order is a browser stand-in for a signed authorization entry: no key or signature exists in the page.

## How it works

```mermaid
sequenceDiagram
    autonumber
    participant S as Submitter (anyone)
    participant X as Executor (sole spender)
    participant G as Mandate Gate
    participant T as RWA Token
    participant I as Demo Identity
    S->>X: execute(id, from, to, amount)
    X->>G: stage(id, from, to, amount, corr)
    Note over X: attests (id, from, to, amount, corr)<br/>for its next call only
    X->>T: transfer_from(Executor, from, to, amount)
    T->>I: verify both parties
    Note over T: spends allowance and updates balances
    T->>G: transferred(...) compliance hook
    Note over G: token, spender, staged context, Executor attestation,<br/>then mandate: payee, not revoked, not expired, within cap,<br/>then the agent's authorization of the exact tuple
    G-->>T: ok: record spending, advance sequence, emit mandate_executed
    X->>G: ctx(from, to) must be empty
```

The contracts make no `try_` calls. Any failure stops the whole invocation and reverts the contract-state changes made by that invocation: balances, allowance, staged context, spending and sequence. The tests check this ([atomicity tests](integration-tests/tests/atomicity.rs)).

| Contract | Role |
|---|---|
| [Mandate Gate](contracts/mandate-gate/src/lib.rs) | Stores mandates and their state. Issuance requires the holder and the issuer. Revocation requires the holder. As the token's compliance hook, it enforces the mandate on every delegated transfer and emits `mandate_issued`, `mandate_revoked` and `mandate_executed` events (schema v1). |
| [Executor](contracts/executor/src/lib.rs) | The only spender. It exports only its constructor and `execute`. It stages the transfer context, attests to it for exactly the next call, triggers `transfer_from` and checks that the hook consumed the context. Its constructor refuses a Gate whose configuration names a different Executor. |
| [RWA Token](contracts/rwa-token/src/lib.rs) | Built on OpenZeppelin `stellar-tokens` 0.8.0: issuer minting, holder approval and delegated `transfer_from`. Direct, forced and recovery transfers are intentionally absent, so every movement passes through the Gate. |
| [Demo Identity](contracts/demo-identity/src/lib.rs) | An administrator-maintained eligibility list. The token checks both parties on every transfer. It is a stand-in for real identity checks and performs no KYC. |

The shared types and encodings are in [`crates/mandate-interfaces`](crates/mandate-interfaces/src/lib.rs). The versioned interface package, with Wasm, specs, ABI and checksums, is in [`dist/mandate-interfaces/v2`](dist/mandate-interfaces/v2/). The full specification is in [docs/TASK-005-CONTRACT-INTERFACES.md](docs/TASK-005-CONTRACT-INTERFACES.md).

**Deployment order** (the Testnet instances are listed in [the receipts](docs/TESTNET-RECEIPTS.md)). All four addresses are computed in advance from the deployer address, one salt per contract and the network ID. The order is Identity → Gate → Executor → Token. The Gate must exist before the Executor, because the Executor's constructor reads the Gate's configuration and fails with `WrongWiring` unless the Gate names it.

## What is different here

- **Selective revocation with a shared spender.** In this demo each agent has one mandate. Revoking M-02 blocks pending and future orders under that ID. Other valid mandates remain active, including any other mandate held by the same agent. The Executor stays authorized, and the allowance is not reset. The control scenario shows the counterfactual.
- **Policy on the token's transfer path.** The mandate is enforced inside the token's compliance hook. It does not depend on the client or wallet that submits the transfer.
- **Delegation and eligibility as independent controls.** The holder administers mandates. A separate administrator controls who may hold the token. Tests show that each control works without the other ([independence tests](integration-tests/tests/independence.rs)).
- **Exact, single-use authorization.** The agent signs the full tuple, including the mandate sequence. A prepared order cannot be replayed, redirected, resized or reused after revocation.

We do not claim that the pattern is new to the ecosystem, and we do not claim regulatory compliance or customer adoption.

## Three levels of execution

The table distinguishes two local environments from the Testnet receipts.

| Level | What actually runs | Signatures | Status |
|---|---|---|---|
| **Browser simulation** (`web/`) | A JavaScript model of the two journeys, with the same values as the contracts | None. Prepared orders are simulated. | 106 unit tests and 280 browser checks on the built site, all passing |
| **Local Soroban host** (`integration-tests/`) | The four contracts, natively and as compiled Wasm, on `soroban-env-host` 28.0.2 | Real Ed25519 signatures with test keys generated for each run | Full contract suites passing in both modes (below) |
| **Stellar Testnet** (`scripts/testnet/`, `infra/testnet/`) | Only the transactions listed in the receipts. Steps without a receipt were not run on Testnet. | Testnet accounts, no real assets | On Stellar Testnet: 19 confirmed transactions: 4 of 4 contract Wasm modules uploaded (Demo Identity, Mandate Gate, Executor and RWA Token), 4 contract instances created and 11 contract invocations in the selective revocation scenario. According to the demo run record, Ember's earlier order was refused in a simulation against the live Testnet state; it was never submitted and is not a transaction. The control scenario was not run on Testnet; it is a local simulation only. See the [receipts](docs/TESTNET-RECEIPTS.md). |

**Results on the local host.** Measured on the integration commit `5eeecf8`, except where noted. The contracts and the web demo have not changed since that revision.

- Every Wasm file builds identically twice from the locked sources. Only the Gate changes between interface packages v1 and v2.
- The contract matrix passes natively and as Wasm. The earlier regression suite has 27 tests per mode. The event and independence suites have 16 tests per mode, and native and Wasm produce the same 90 result lines. The ported reference suite has 51 tests. The ABI, generated-client and resource tests also pass.
- The offline Testnet tooling passes 354 tests on Python 3.14 and on Python 3.9 at commit `d787a5b`, which adds the I-04 recovery tests to the 334 measured at `5eeecf8`. The 22 shared feed-delivery cases give 44 out of 44 correct decisions.

| Wasm (v2 package) | Bytes | SHA-256 |
|---|---:|---|
| `mandate_gate.wasm` | 15,174 | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` |
| `executor.wasm` | 3,473 | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` |
| `rwa_token.wasm` | 12,218 | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` |
| `demo_identity.wasm` | 2,202 | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` |

These hashes identify files. They are not contract IDs. The [reproduction guide](docs/REPRODUCE.md) explains how to rerun every check.

## Trust model

| Actor | Can | Cannot |
|---|---|---|
| Holder (principal) | Approve the Executor's allowance, co-authorize mandates, revoke a mandate at any time | Undo a revocation. Revocation is terminal. |
| Issuer | Co-authorize mandates, mint, choose the Gate, Executor and identity contract at deployment | Move holder funds or change the Gate's configuration afterwards. The Gate has no setter. |
| Eligibility administrator | Add or remove accounts from the eligibility list | Issue, revoke or execute mandates |
| Agent | Authorize one exact transfer within its mandate | Exceed the cap, pay another payee, act after expiry or revocation, or replay a sequence |
| Submitter or relayer | Submit `Executor.execute` and choose the moment within the authorization's validity window | Change any field of the authorized tuple |
| Executor | Act as the single spender, in a fixed sequence: stage, attest, `transfer_from`, check | Be reconfigured or upgraded. It has no setter and no upgrade function. |

**Assumptions and boundaries.**

- **The Executor is a trust boundary.** The Gate verifies that the configured Executor attested the exact transfer. It cannot prove that the context was staged in the same call frame, so it relies on the Executor's minimal code and on its fixed address in the Gate configuration. A malicious contract at that address could re-attest a leftover context in the same ledger. It would still need the agent's valid authorization to move funds. Verify the deployed code hash and the wiring before relying on a deployment.
- **A revoked order fails before the agent's signature is checked.** The Gate checks payee, revocation, expiry and cap first. It checks the agent's authorization last. A rejection caused by revocation therefore does not show that the prepared order carried a valid signature. That requires a separate check.
- **No contract exposes an upgrade function.** A fix means a new deployment.
- **Local resource measurements do not predict network fees.** Archived eligibility records must be restored before use, because the TTL is about 31 days.

## Limitations

- **Testnet only.** On Stellar Testnet: 19 confirmed transactions: 4 of 4 contract Wasm modules uploaded (Demo Identity, Mandate Gate, Executor and RWA Token), 4 contract instances created and 11 contract invocations in the selective revocation scenario. According to the demo run record, Ember's earlier order was refused in a simulation against the live Testnet state; it was never submitted and is not a transaction. The control scenario was not run on Testnet; it is a local simulation only. There is no Mainnet deployment. Anything not listed in the [receipts](docs/TESTNET-RECEIPTS.md) stays pending in the [evidence register](docs/TESTNET-EVIDENCE.md).
- **Prototype scope.** The token supports delegated transfers only. Full SEP-41, SEP-57 or T-REX conformance is not claimed. Demo Identity performs no KYC. There is no production audit and no real asset backing.
- **The browser model is didactic.** It shows the order of checks for explanation. It does not model nonces, authorization expiry, host rollback or real signatures. It has been tested on Chrome and Chromium only. Safari, Firefox, physical devices and screen readers have not been tested.
- **The feed reader is not active.** The site ships with public evidence display disabled. The C-01 delivery reader is tested offline and excluded from the distribution.
- **Reviews were internal.** Development used AI-assisted implementation and AI-assisted reviews. These are not an external security audit. See [docs/README.md](docs/README.md).

## Repository map

| Path | Contents |
|---|---|
| `contracts/` | The four Soroban contracts |
| `crates/mandate-interfaces/` | Shared types, errors, events and authorization encodings |
| `integration-tests/` | Native and Wasm test harness, journeys, atomicity, authorization, events and resources |
| `dist/mandate-interfaces/` | Versioned interface packages v1 and v2: Wasm, specs, ABI and checksums |
| `web/` | Browser demo, static packaging (`web/tools/`) and test suites |
| `scripts/testnet/`, `infra/testnet/`, `tests/testnet/` | Offline Testnet tooling (`mt7`), deployment plan, schemas and synthetic fixtures |
| `scripts/testnet-runner/`, `evidence/testnet-revocation/` | The runner that executed the Testnet revocation journey, and the record of that run |
| `scripts/*.sh`, `scripts/lib/` | Reproducible build and test scripts for the contracts |
| `reference/`, `spikes/`, `evidence/`, `results.txt` | Frozen reference implementation, the design spike and hash-pinned historical evidence |
| `docs/` | [Documentation index](docs/README.md), interface specifications and engineering reports |

## More

- [Reproduce the results](docs/REPRODUCE.md)
- [Testnet receipts](docs/TESTNET-RECEIPTS.md) and [evidence register](docs/TESTNET-EVIDENCE.md)
- [Reproduce the Testnet journey](docs/TESTNET-REPRODUCTION.md)
- [Contributing](CONTRIBUTING.md) · [Security policy](SECURITY.md) · [Third-party notices](THIRD-PARTY-NOTICES.md)
- Stellar documentation: [authorization](https://developers.stellar.org/docs/learn/fundamentals/contract-development/authorization), [testing contract authorization](https://developers.stellar.org/docs/build/guides/testing/test-contract-auth), [SEP-57](https://github.com/stellar/stellar-protocol/blob/master/ecosystem/sep-0057.md)

## License

The original Mandate code and documentation are licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) for project attribution.

The Mandate name and logo identify this project. The license does not grant trademark rights. Section 6 permits customary references to the origin of the work. The logo (`web/mark.svg`), illustration (`web/agents.png`) and portraits (`web/nova.jpg` and `web/ember.jpg`) are excluded from the Apache license.

Third-party components retain their own terms. Manrope is distributed under the [SIL Open Font License 1.1](web/OFL.txt). See [third-party notices](THIRD-PARTY-NOTICES.md).
