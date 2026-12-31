# Stellar Testnet evidence register

**Confirmed receipts are listed in [TESTNET-RECEIPTS.md](TESTNET-RECEIPTS.md). On Stellar Testnet: 19 confirmed transactions: 4 of 4 contract Wasm modules uploaded (Demo Identity, Mandate Gate, Executor and RWA Token), 4 contract instances created and 11 contract invocations in the selective revocation scenario. According to the demo run record, Ember's earlier order was refused in a simulation against the live Testnet state; it was never submitted and is not a transaction. The control scenario was not run on Testnet; it is a local simulation only. Every entry below that is not in that list remains pending.** Record each observation under its actual evidence class. Only a terminal network response linked to the correct attempt establishes inclusion. The browser demo, local test output, example responses and fixture identifiers are not evidence and must never be copied into this register.

## Release identity

| Field | Value |
|---|---|
| Network and network passphrase | Pending |
| Source commit of the deployed code | Pending |
| Build manifest and toolchain used | Pending |
| Deployer and relayer accounts (public addresses only) | Pending |
| UTC observation window and ledger range | Pending |
| Public feed file, its SHA-256 digest and verification date | Pending |

## Contract code

These SHA-256 values identify the local [v2 Wasm files](../dist/mandate-interfaces/v2/SHA256SUMS). They are **not** contract IDs or transaction hashes. Before marking any instance verified, check that the code installed on the network has exactly these hashes.

| Component | Local Wasm SHA-256 | Upload transaction and ledger | Installed code hash observed |
|---|---|---|---|
| Demo Identity | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` | Pending | Pending |
| Mandate Gate | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` | Pending | Pending |
| Executor | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` | Pending | Pending |
| RWA Token | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` | Pending | Pending |

## Contract instances

The [scenario plan](../infra/testnet/scenarios.v1.json) runs each scenario on its own instance set, with its own salt namespace. Record each set separately, and do not reuse an instance from one scenario as evidence for another.

| Component | Scenario B (control): contract ID, creation transaction, ledger | Scenario C (selective revocation): contract ID, creation transaction, ledger |
|---|---|---|
| Demo Identity | Pending | Pending |
| Mandate Gate | Pending | Pending |
| Executor | Pending | Pending |
| RWA Token | Pending | Pending |
| Gate ↔ Executor wiring checked | Pending | Pending |

## Journey receipts

Run B first as a positive control. Confirm B4 before preparing C3. Use separate instances and authorizations. Record one row per invocation. Expected values come from the plan and the local tests. They stay hypotheses until observed on the network. Parameters: holder balance 1,000, shared allowance 400, mandate cap 200, transfers of 50.

For every terminal receipt, record the transaction hash with a public lookup link, the ledger number, the UTC time, the observed status, the result or error, and a state readback.

### Scenario B: control, no revocation

| # | Operation | Expected | Transaction, ledger and status | Observed state |
|---|---|---|---|---|
| B0.1 | Set eligibility for Holder | Accepted | Pending | Pending |
| B0.2 | Set eligibility for Atlas | Accepted | Pending | Pending |
| B0.3 | Set eligibility for Vega | Accepted | Pending | Pending |
| B0.4 | Mint 1,000 MDA to Holder | Accepted | Pending | Pending |
| B0.5 | Approve 400 MDA for Executor | Accepted | Pending | Pending |
| B0.6 | Issue M-01 to Nova | Accepted | Pending | Pending |
| B0.7 | Issue M-02 to Ember | Accepted | Pending | Pending |
| B1 | Nova pays 50 | Accepted | Pending | Pending |
| B2 | Ember pays 50 | Accepted | Pending | Pending |
| B3 | Ember prepares a 50 order (sequence 1) off-chain | No transaction | Not applicable | See note on preparation |
| B4 | Submit Ember's prepared order | Accepted | Pending | Pending |
| B5 | Nova pays 50 | Accepted. Final state: holder 800, fund 200, allowance 200, Ember sequence 2 | Pending | Pending |

### Scenario C: selective revocation

| # | Operation | Expected | Transaction, ledger and status | Observed state |
|---|---|---|---|---|
| C0.1 | Set eligibility for Holder | Accepted | Pending | Pending |
| C0.2 | Set eligibility for Atlas | Accepted | Pending | Pending |
| C0.3 | Set eligibility for Vega | Accepted | Pending | Pending |
| C0.4 | Mint 1,000 MDA to Holder | Accepted | Pending | Pending |
| C0.5 | Approve 400 MDA for Executor | Accepted | Pending | Pending |
| C0.6 | Issue M-01 to Nova | Accepted | Pending | Pending |
| C0.7 | Issue M-02 to Ember | Accepted | Pending | Pending |
| C1 | Nova pays 50 | Accepted | Pending | Pending |
| C2 | Ember pays 50 | Accepted | Pending | Pending |
| C3 | Ember prepares a 50 order (sequence 1) off-chain | No transaction | Not applicable | See note on preparation |
| C4 | Holder revokes mandate 2 | Accepted, `mandate_revoked` emitted | Pending | Pending |
| C5 | Present the earlier order and label the actual result | Expected refusal with Gate error `Revoked` (code 10) | Pending | Pending |
| C6 | Nova pays 50 | Accepted. Final state: holder 850, fund 150, allowance 250, Ember sequence 1 | Pending | Pending |

### Evidence for the earlier order

Record B3 and C3 as off-chain preparation. In C, verify the signed authorization during an enforcing simulation while M-02 is active. Compare the exact signed entry presented later with the one checked earlier. Keep reusable authorization bytes private. Record independent timing evidence if available. Without it, describe the order as observed by the operator.

For C5, record a simulation refusal or pre-inclusion rejection in its own category. Use no inclusion ledger for either. An unresolved submission stays inconclusive. If a terminal failure is confirmed, identify the contract and error before attributing it to revocation. Read back the state before and after the attempt.

## What a reviewer can establish

- **Check each element independently:** the network, the installed code, the instance wiring, each transaction result and the ledger order.
- **For C5, check the failure reason.** The rejection must come from the revocation, with Gate error 10. Expiry, cap, eligibility or a malformed submission are different failures. The Gate checks revocation before the agent's authorization, so this rejection does not show that the prepared order was validly signed.
- **Preparation has no transaction hash.** To show that the order was prepared before the revocation, verify the order binding and its validity window separately. If the public record lacks that observation, mark the claim unverified. Never publish a reusable authorization.
- **Keep the categories apart.** Simulation, refusal before inclusion, pending status and confirmed failure are different outcomes. Only terminal network observations belong in a confirmed public feed. Mark unavailable results as unavailable, and never fill an observation from an expected value.
- **A digest proves file integrity only.** The [public feed](../infra/testnet/public/feed.v1.json) and its digest can be checked offline with the commands in the [reproduction guide](REPRODUCE.md). That shows the file is intact, not that a transaction was included in the ledger.
- **Publish only the fields needed for verification.** Leave out private keys, local paths, credentials, raw authorization material and personal data. Public evidence display on the website stays disabled until it is reviewed separately.
