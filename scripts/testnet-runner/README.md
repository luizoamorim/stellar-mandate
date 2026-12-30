# Mandate Testnet runner

This runs the Mandate journeys on **Stellar Testnet** against the four reviewed v2 Wasm modules in `wasm/`. Each module is byte-identical to `dist/mandate-interfaces/v2/wasm/`, and its SHA-256 is pinned in `mandate.cjs`.

Every run creates its own throw-away identities, funded by Friendbot and held in memory only, and its own contract instances. No key is shipped or written to disk.

[docs/TESTNET-REPRODUCTION.md](../../docs/TESTNET-REPRODUCTION.md) is the step-by-step guide: prerequisites, expected output and how to handle interruptions.

## Status

- **`mandate.cjs`**: SHA-256 `96714b6b1bd6aa76be90581aea48ce15b65bb70ddd1475d4f85e81b672e8055e`. It is the exact file that ran the reference revocation journey on 2026-12-29: 18 transactions, all `SUCCESS`. The record is in [`evidence/testnet-revocation/evidence.json`](../../evidence/testnet-revocation/evidence.json).
- **Control scenario**: `--scenario control` has **not** been run on Testnet.
- **Offline tests**: `npm test` runs 16 tests against a synthetic JavaScript model of the contracts, not the Wasm and not the network.
- **`observation.cjs`**: a read-only helper added for publication. It is not part of the runner that executed the journey. `capture` stores the public RPC's answers about a run. `replay` runs the unchanged `verify` of `mandate.cjs` on those stored answers, offline. The reference observation is [`evidence/testnet-revocation/observation-6522254.json`](../../evidence/testnet-revocation/observation-6522254.json).

## Commands

```sh
npm ci --ignore-scripts --no-audit --no-fund   # @stellar/stellar-sdk 17.4.0, pinned by package-lock.json
npm test                                       # offline
node mandate.cjs plan                          # offline
node mandate.cjs run --confirm "TESTNET ONLY WITH NEW IDENTITIES" --scenario revocation --mirror <persistent dir> --out <new dir>
node mandate.cjs verify <dir>/evidence.json    # read-only
node mandate.cjs reconcile <persistent dir>    # read-only, after a STOP or an interrupted run
node observation.cjs replay <observation.json> <evidence.json>   # offline
```

Node.js 22.12 or newer is required. The runner was tested with 24.10.0. `MANDATE_SDK=<path>` can point to another build of the same SDK version.

## Fixed limits

None of these limits is configurable.

- **Network.** The RPC is `https://soroban-testnet.stellar.org`. The runner refuses any network whose passphrase is not `Test SDF Network ; September 2015`.
- **Demo Identity code.** The runner never uploads it. That code must already be live on Testnet. The runner funds the six accounts through Friendbot first, then checks the codes. If the code is absent, the run stops before any upload or transaction of its own. If it is archived, the run stops at the first simulation that needs a restore.
- **Revocation journey.** At most 18 submissions.
- **Fees.** At most 10 test XLM per transaction and 60 test XLM per run, summed over the maximum fees.
- **Transaction validity.** A 30-ledger window for every transaction.
- **Checks before signing and again before sending:**
  - network;
  - source sequence;
  - untouched write footprint;
  - newest ledger at most `max - 6`;
  - a read no older than 15 s.
- **Journal.** The hash and window are written, with fsync, to the run journal and to the mirror before signing. `send_started` is written before the single send.
- **After a send**, anything not proven is `uncertain`:
  - nothing is resent;
  - no new run starts on the same mirror until `reconcile` closes the attempt.
- **No resume and no failing transactions.** Keys exist only in memory, and no intentionally failing transaction is sent.

## Limits of the claims

- **The Gate #10 refusal** of Ember's earlier order is a **simulation**. The ledger holds no record of it.
- **Signature check order.** Gate #10 is raised before the agent's signature is checked. The earlier signature check is operational evidence from the run record.
- **"Signed before revoked"** rests on the local journal and ledger numbers, unless `--pause-before-revoke` is used so that a third party records the digests first.
- **`verify` and live state.** `verify` also compares the run's live state with the fixed final vector. For the reference run, it is expected to fail from ledger 6,548,607 (about 2027-01-01 01:25 UTC), when the allowance expires. This is not a failure of the revocation.
- **`verify` and the RPC history.** The public RPC keeps about 7 days of transactions. After that, `verify` fails at its first step.
- **Explorers and Testnet.** Explorer availability and Testnet continuity are not guaranteed. After these dates, use the committed receipts and evidence, `observation.cjs replay`, and the local tests. See [Time limits](../../docs/TESTNET-REPRODUCTION.md#time-limits).
- **Demo Identity is not KYC.** Nothing here involves Mainnet or real value.
