# Reproduce the Mandate revocation journey

This guide is for anyone evaluating Mandate from a fresh clone of the public repository. It has three independent levels:

| Level | What you do | What you need | Time |
|---|---|---|---|
| [1. Verify the on-chain evidence](#level-1--verify-the-existing-on-chain-evidence) | Open explorer links and read the result | A browser | about 2 minutes |
| [2. Reproduce locally](#level-2--reproduce-locally) | Run the demo and the tests on your machine | Node.js, and Rust for the contract tests | 2 to 10 minutes |
| [3. Reproduce on Stellar Testnet](#level-3--reproduce-on-stellar-testnet) | Run the whole journey again with new accounts and new contract instances | Node.js and internet access | about 5 minutes |

Everything here is **Stellar Testnet only** (`Test SDF Network ; September 2015`). Nothing involves Mainnet or real value. Nova and Ember are scripted agents. No AI model takes part in any run.

> **Time limits.** Live Testnet reads of the reference run change over time. The first change comes at ledger 6,548,607 (about 2027-01-01 01:25 UTC), when the allowance expires. See [Time limits](#time-limits) before relying on a live read.

## What kind of evidence each claim rests on

| Kind | Where it lives | Examples |
|---|---|---|
| **Ledger transaction** | Stellar Testnet. Explorers and the RPC show it while they serve it. | The 19 transactions below: 1 code upload (U1) and 18 in the revocation run (R3) |
| **Testnet simulation** | The run's record only. A simulation is never submitted, so it has no hash, ledger, fee or explorer link. | Ember's earlier order refused with Gate error #10 after the revocation |
| **Run record** | `evidence/testnet-revocation/evidence.json`, written by the runner | Pre-signature checks, refusals in simulation, intermediate balances |
| **Dated RPC observation** | `evidence/testnet-revocation/observation-6522254.json`: the public RPC's answers collected on 2026-12-30 over ledgers 6,522,254 and 6,522,255, not an atomic snapshot ([details](#23-testnet-runner-offline)) | The 18 R3 transactions with their envelopes, results and events; the final state; the time-to-live of each entry |
| **Local only** | Your machine | The control scenario (no revocation), the browser demo, the Rust tests |

The control scenario has **not** run on Testnet. Its results come from the browser simulation and the local Rust tests only.

## Time limits

The values in this guide describe the **end of the reference run**, at ledger 6,498,621 (2026-12-29 03:59:26 UTC). They are a snapshot. Live reads of the same contracts change over time, for different reasons:

| Notion | Reference run | What it means for you |
|---|---|---|
| **Historical state** (confirmed) | At ledger 6,498,621: holder 850, Atlas Fund 150, allowance 250. Nova spent 100 at seq 2, active. Ember spent 50 at seq 1, revoked. | Fixed. It is in the receipts, in `evidence.json` and in the dated observation. |
| **Current state** (queryable) | Observed on 2026-12-30 from 12:48 UTC: the same values. The state reads report ledger 6,522,255. | A live read returns what the ledger holds today. It changes as the rows below take effect. |
| **Allowance expiry** (logical) | `approve` set `live_until_ledger` to 6,548,606. The allowance is a temporary entry with that same time to live. | From ledger 6,548,607 (about 2027-01-01 01:25 UTC), `allowance` reads 0 and the live-state check of `verify` fails. This is not a failure of the revocation. A temporary entry cannot be restored. |
| **Mandate expiry** (logical) | Both grants have `expires` 6,500,606. That ledger closed on 2026-12-29 at 06:44:51 UTC, about 2 h 45 min after the run. | Since then the Gate refuses every new order under M-01 or M-02. The revoked flag of M-02 stays stored. Nova was unrevoked at the end of the run. |
| **Time to live of contracts and data** | Codes live through ledgers 6,619,419 to 6,619,550, and instances through 6,619,551 to 6,619,557. Supply, mandate states and grants live through 6,619,565 to 6,619,571. All of these are about 2027-01-05 03:46–03:59 UTC. Balances live through 7,017,014 and 7,017,016 (about 2027-01-28), eligibility through 7,034,280 to 7,034,284 (about 2027-01-29). | After its time to live, an entry is archived. Reading it then needs a restore, which is a write. A new Testnet run stops once the Demo Identity code is archived. Someone may extend these entries; this guide does not promise it. |
| **RPC history retention** | The public RPC keeps 120,960 ledgers (about 7 days) of transactions. The R3 transactions leave it between ledgers 6,619,547 and 6,619,581 (about 2027-01-05 03:57–04:00 UTC). | `getTransaction` then answers NOT_FOUND, and `verify` fails at its first step. Extending a time to live does not change this window. |
| **Independent reproduction** in new instances | Not affected by the rows above, except the code time to live | Your run creates its own accounts, allowance and mandates, each with its own new expiry ledgers ([Level 3](#level-3--reproduce-on-stellar-testnet)). |

Dates are projected at the measured pace of about 5.0 seconds per ledger. The ledger number prevails over the date. All values were read on 2026-12-30.

> The reference run ended with 250 MDA of allowance. Its temporary entry is valid through ledger 6,548,606. Both grants expired after ledger 6,500,606. Nova was unrevoked at the end of the run. The historical verify command also compares live state and is expected to fail after the allowance expires, even while transaction history is available. RPC history rolls off independently. Explorer availability and Testnet continuity are not guaranteed. Use the committed receipts and evidence for the historical record, and the local tests to reproduce the behavior.

**How to verify after these dates**

1. **Read the committed record:**
   - [the receipts](TESTNET-RECEIPTS.md);
   - [`evidence.json`](../evidence/testnet-revocation/evidence.json), SHA-256 `6f2fb82e3a62f54a45d77ff9f6922ec928d80a94ba40ff819f85026b195ff048`;
   - [the dated observation](../evidence/testnet-revocation/observation-6522254.json).
2. **Replay the verification offline** ([Level 2.3](#23-testnet-runner-offline)). The same `verify` code runs against the stored RPC answers, without network access.
3. **Reproduce the behavior locally** with the Rust tests and the demo ([Level 2](#level-2--reproduce-locally)).
4. **Open the explorer links**, if the explorer still serves them.

---

## Level 1 — Verify the existing on-chain evidence

No installation, wallet or account is needed. The explorer links work only while the explorer serves Testnet history. See [Time limits](#time-limits).

### The four contracts

All four were created in the revocation run from the reviewed v2 Wasm. You can match each code hash with [`dist/mandate-interfaces/v2/SHA256SUMS`](../dist/mandate-interfaces/v2/SHA256SUMS).

| Contract | Contract ID | Wasm SHA-256 |
|---|---|---|
| Demo Identity | [`CBPSGFSYFFXCIMVTNMWVZ4P2RBGWB7YH5V4HGJGIQL7FVHL2E77FJB3J`](https://stellar.expert/explorer/testnet/contract/CBPSGFSYFFXCIMVTNMWVZ4P2RBGWB7YH5V4HGJGIQL7FVHL2E77FJB3J) | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` |
| Mandate Gate | [`CB2ZKY4F7AGXMVKDH6SIXIK6MQHASN6MWML3WHHE37PPFTCHA2QVX665`](https://stellar.expert/explorer/testnet/contract/CB2ZKY4F7AGXMVKDH6SIXIK6MQHASN6MWML3WHHE37PPFTCHA2QVX665) | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` |
| Executor | [`CBNG6PFAJCZU7UQOC2FXIND4B5ARA2EGA637DRRR3OXLMBIGOSOHARB7`](https://stellar.expert/explorer/testnet/contract/CBNG6PFAJCZU7UQOC2FXIND4B5ARA2EGA637DRRR3OXLMBIGOSOHARB7) | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` |
| RWA Token (MDA) | [`CDDDVWKNGSVTCU7EAJ5OMFJOGKIEBVH6UDVFIF7PBJXBGL75VHIZFEJA`](https://stellar.expert/explorer/testnet/contract/CDDDVWKNGSVTCU7EAJ5OMFJOGKIEBVH6UDVFIF7PBJXBGL75VHIZFEJA) | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` |

### The essential transactions

| Step | What it does | Transaction | Ledger | Contract events |
|---|---|---|---:|---|
| Issue M-01 | Nova's mandate: cap 200 MDA, payee Atlas Fund | [`039c8eaa…`](https://stellar.expert/explorer/testnet/tx/039c8eaae1a9ed5aad4566198145c36e3194be1af1a54574b7c4d1c00e7ae8b1) | 6498610 | `mandate_issued` |
| Issue M-02 | Ember's mandate, with the same cap and payee | [`d5b28a39…`](https://stellar.expert/explorer/testnet/tx/d5b28a39c05e1a521a0dfee4c469eddae9ecbd062310cb6e758418dc62568ae8) | 6498612 | `mandate_issued` |
| Nova pays 50 | Executes through the shared Executor | [`08fdf51e…`](https://stellar.expert/explorer/testnet/tx/08fdf51e06a3f4bcf5706c96adb6de7c6056d6055e3f649b907168a60d11dc7c) | 6498614 | `mandate_executed`, `transfer` |
| Ember pays 50 | Same Executor, relayer, holder and payee | [`fe232b8b…`](https://stellar.expert/explorer/testnet/tx/fe232b8bddb340072709002a6a5f1e5fb8af6c28664e356d3e7b6f7754e63027) | 6498616 | `mandate_executed`, `transfer` |
| **Revoke M-02** | The holder revokes Ember's mandate only | [`77088cc9…`](https://stellar.expert/explorer/testnet/tx/77088cc922878669c32a077d4ddf18e684ce0d92d49cb2a3c9a18644cf833eb0) | 6498619 | `mandate_revoked` |
| **Nova pays 50 again** | Nova still settles after the revocation | [`46227bd5…`](https://stellar.expert/explorer/testnet/tx/46227bd5dda29c1d769762975d6983a6b3ab5aa9f7cd2aededc83b050598be93) | 6498621 | `mandate_executed`, `transfer` |

The full list of the 19 transactions is in [the receipts](TESTNET-RECEIPTS.md) and in [Reference results](#reference-results) below.

### How to check the revocation and Nova's later payment

1. Open the **Revoke M-02** transaction. It succeeded in ledger 6498619. It calls `revoke` with mandate ID 2 on the Mandate Gate. The Gate emits one `mandate_revoked` event, with topics `mandate_revoked, 2` and data `seq 1`. Ember's mandate was revoked at sequence 1, after its one payment.
2. Open **Nova pays 50 again**. It succeeded in ledger 6498621, two ledgers after the revocation. The Gate emits `mandate_executed` for mandate **1**, with `amount 50` and `seq_after 2`. The token emits a `transfer` of 50 from the holder (`GDPJ…HMQE`) to Atlas Fund (`GDAH…4OKB`). It goes through the same Executor as Ember's earlier payment.
3. Compare the two payments before the revocation (ledgers 6498614 and 6498616). Both agents used the same Executor (the only spender) and the same allowance. The revocation stopped only Ember.

How to read the events:

- `mandate_issued`: the holder and the issuer created a mandate.
- `mandate_executed`: the Gate accepted a delegated transfer under that mandate and advanced its sequence.
- `transfer`: the token moved the balance.
- `mandate_revoked`: the holder ended a mandate. Revocation is permanent.

### Balances over time

This is the historical state during the run. The intermediate rows come from the run record. The final row was re-read from Testnet by the reviewer on 2026-12-29 and observed again on 2026-12-30, in state reads that report ledger 6,522,255.

| After | Holder | Atlas Fund | Allowance left | Nova spent / seq | Ember spent / seq |
|---|---:|---:|---:|---|---|
| Mint and approve | 1000 | 0 | 400 | 0 / 0 | 0 / 0 |
| Nova pays 50 | 950 | 50 | 350 | 50 / 1 | 0 / 0 |
| Ember pays 50 | 900 | 100 | 300 | 50 / 1 | 50 / 1 |
| Ember revoked | 900 | 100 | 300 | 50 / 1 | 50 / 1 |
| Nova pays 50 again (end of run) | **850** | **150** | **250** | **100 / 2** | **50 / 1** |

### The refused order is a simulation, not a transaction

Before the revocation, Ember signed one more 50 MDA order (mandate 2, sequence 1). After the revocation, the runner simulated that exact order against the live Testnet state at ledger 6498619. That is the ledger that contains the revocation. The Gate refused it with error **#10**, and the order was never submitted.

So:

- there is **no hash, ledger, fee or explorer link** for the refusal, and it is not counted among the 19 transactions;
- the refusal is recorded by the runner (`evidence.json`, check `pre-signed order refused after revocation (Gate #10)`, entry SHA-256 `efc0bd5b8487eb0c7430a68299708ec21e5d3179ef4eb55dffa3e78f1da9d3d0`);
- the reviewers did not independently authenticate the Gate #10 diagnosis or the earlier signature check. Both are statements of the run record;
- the ledger shows the consequence: Ember's spent amount and sequence stay at 50 / 1 after the revocation.

The Gate checks revocation **before** the agent's signature. A refusal for revocation therefore does not show, by itself, that the old order was validly signed. The runner checked that signature separately, while M-02 was still active. That check is also part of the run record.

### Optional: read the live state yourself (time-limited)

With the [Stellar CLI](https://developers.stellar.org/docs/tools/cli) 28.1.0 installed, these read-only calls simulate a view and send nothing. They need no key. The holder's public address stands in as the simulation source.

The comments show the values in the dated observation, whose state reads report ledger 6,522,255. They hold only within the [time limits](#time-limits):

- `allowance` reads 250 through ledger 6,548,606 and 0 after it;
- every read fails once its entries are archived, from about 2027-01-05. Do not restore entries to read them, because a restore is a write.

```sh
H=GDPJFCBS4M4ZT7OPIST452KL4CAZGH32YL7QQBEMPLELOBNMZ5VCHMQE   # holder
A=GDAHAC6LGS62WLOTSZWCJN76IGEQFD642XUL7YS7KNGKO4JEGXX34OKB   # Atlas Fund
TOKEN=CDDDVWKNGSVTCU7EAJ5OMFJOGKIEBVH6UDVFIF7PBJXBGL75VHIZFEJA
GATE=CB2ZKY4F7AGXMVKDH6SIXIK6MQHASN6MWML3WHHE37PPFTCHA2QVX665
EXECUTOR=CBNG6PFAJCZU7UQOC2FXIND4B5ARA2EGA637DRRR3OXLMBIGOSOHARB7
stellar contract invoke --network testnet --source-account $H --send=no --id $TOKEN -- balance --owner $H        # "850"
stellar contract invoke --network testnet --source-account $H --send=no --id $TOKEN -- balance --owner $A        # "150"
stellar contract invoke --network testnet --source-account $H --send=no --id $TOKEN -- allowance --owner $H --spender $EXECUTOR   # "250", then "0" after ledger 6548606
stellar contract invoke --network testnet --source-account $H --send=no --id $GATE -- state --id 1   # revoked false, seq 2, spent 100
stellar contract invoke --network testnet --source-account $H --send=no --id $GATE -- state --id 2   # revoked true,  seq 1, spent 50
stellar contract invoke --network testnet --source-account $H --send=no --id $GATE -- grant --id 2   # Ember's mandate: cap 200, payee Atlas, expires 6500606
```

A testnet reset would erase the network's state and history. The committed receipts, `evidence.json` and the dated observation would then be the only record.

---

## Level 2 — Reproduce locally

Nothing in this level uses the network, except the dependency installs noted below and the optional live `verify`.

**Prerequisites**

| Tool | Version | Needed for |
|---|---|---|
| Git | any recent | clone |
| Node.js | 22.12 or newer (tested with 24.10.0) | demo, web tests, Testnet runner |
| npm | bundled with Node (tested with 11.6.1) | the runner's one dependency |
| Python | 3.9 or newer, standard library only (tested with 3.14.2) | `mt7` offline checks |
| Rust | 1.100.1 with target `wasm32v1-none` | contract tests (optional) |
| Stellar CLI | 28.1.0 | contract build and one runner test (optional) |

```sh
git clone https://github.com/luizoamorim/stellar-mandate.git
cd stellar-mandate
```

### 2.1 Interactive demo (no installation)

```sh
node web/tools/build-dist.mjs && node web/tools/serve-dist.mjs
```

Open <http://127.0.0.1:8090/> and select **Run interactive demo**. The browser simulates both journeys without keys or transactions. The hosted copy is at <https://stellar-mandate.vercel.app/>. [REPRODUCE.md §1](REPRODUCE.md#1-run-the-browser-demo) lists the expected export values. Stop the server with Ctrl+C.

### 2.2 Web tests and contract package checks

```sh
(cd web && node --test 'tests/*.test.mjs')                       # 106 tests
(cd dist/mandate-interfaces/v2 && shasum -a 256 -c SHA256SUMS)   # 17 files OK
scripts/testnet/mt7 artifacts check-set --set-id task-005        # bytes, ABI and metadata of the four v2 Wasm
```

### 2.3 Testnet runner, offline

The runner used for the Testnet run is in [`scripts/testnet-runner/`](../scripts/testnet-runner/). Its only dependency, `@stellar/stellar-sdk` 17.4.0, is pinned with a lockfile. `npm ci` downloads it from the npm registry the first time.

```sh
cd scripts/testnet-runner
npm ci --ignore-scripts --no-audit --no-fund
npm test                     # 16 tests on a synthetic model, no network
node mandate.cjs plan        # prints the journey; no network
```

`npm test` checks the runner logic against a synthetic JavaScript model of the contracts. That model is **not** the Wasm and **not** Testnet. The test that compares contract IDs with `stellar contract id` runs only when the Stellar CLI is on `PATH`.

**Replay the verification offline.** It works at any date and uses no network:

```sh
node observation.cjs replay ../../evidence/testnet-revocation/observation-6522254.json ../../evidence/testnet-revocation/evidence.json
# revocation: 18 transactions and final state confirmed [850, 150, 250, 100, 50, 2, 1]
# replayed offline: 18 stored envelopes hash to their transaction hashes; 4 stored codes match their hashes
# observation: ledger 6522254, 2026-12-30T12:48:56.030Z, https://soroban-testnet.stellar.org. This replays stored RPC answers; it is not a live read.
```

`observation.cjs replay` first checks three things:

- that the observation refers to this exact `evidence.json`;
- that the transaction hash recomputed from each stored envelope equals its transaction hash in the receipts;
- that each stored contract code hashes to its Wasm SHA-256.

It then runs the unchanged `verify` code of `mandate.cjs` on the stored RPC answers.

The replay recomputes each Stellar transaction hash from the Testnet network ID and the transaction body. This check does not cover the outer envelope signatures or prove ledger inclusion. A matching hash alone does not authenticate the signatures attached to the transaction envelope. It shows integrity: the stored transaction bodies, with the Soroban authorizations embedded in them, are the ones the receipts name. The replay verifies no signature.

The RPC responses collected during this observation span ledgers 6,522,254 and 6,522,255. They do not represent an atomic snapshot at a single ledger. Capture started at ledger 6,522,254 and spanned two ledgers. All eight state simulations and the ledger-entry read report latestLedger 6,522,255. Each transaction's inclusion ledger is recorded separately. The file name, the ledger printed by the replay and the phrase "at one ledger" in the file's `note` field refer to the ledger where the capture started. The file is kept as captured.

The status, results, events and state in the file are what the public RPC answered. The network does not sign them, and the file holds no ledger-header chain, so the replay documents that observation. It is not a proof of inclusion. Independent confirmation needs another source, such as your own read of Testnet or an explorer, while they still serve this history. `observation.cjs` is a read-only helper added for publication; it is not part of the runner that executed the journey.

**Optionally, re-check the run live against Testnet.** This only reads from Testnet: it never signs or sends.

```sh
node mandate.cjs verify ../../evidence/testnet-revocation/evidence.json
# revocation: 18 transactions and final state confirmed [850, 150, 250, 100, 50, 2, 1]
```

`verify` fetches each of the 18 transactions and compares its status, ledger and decoded events with the record. It then re-reads the current balances, allowance and mandate states and compares them with the fixed final vector. It therefore depends on the [time limits](#time-limits):

- from ledger 6,548,607 (about 2027-01-01 01:25 UTC) it is expected to stop with `STOP: revocation: state on chain differs from the expected vector`, because the allowance reads 0. This is not a failure of the revocation;
- once the R3 transactions leave the RPC history (about 2027-01-05), it stops at the first transaction.

After these dates, use the offline replay above.

### 2.4 Contract tests on the local Soroban host (optional)

Rust 1.100.1 with `wasm32v1-none` is required. The first run needs `cargo fetch --locked` on a connected machine. This test runs both journeys on the four contracts, natively and on the packaged v2 Wasm:

```sh
MANDATE_WASM_DIR="$PWD/dist/mandate-interfaces/v2/wasm" cargo test --offline --locked -p integration-tests --test journeys -- journeys_control_and_selective_revocation
# test result: ok. 2 passed
```

This is where the control scenario is reproduced (holder 800, Atlas 200, allowance 200, Ember 100 / 2). The complete build-and-test scripts, including two byte-identical Wasm builds, are in [REPRODUCE.md §4](REPRODUCE.md#4-build-and-test-the-contracts).

---

## Level 3 — Reproduce on Stellar Testnet

The runner deploys **your own** set of four contract instances. It funds **six new throw-away accounts** through Friendbot and runs the full revocation journey. It does not touch the instances above, and you need no existing account, wallet or key.

The expired allowance and mandates of the reference run do not affect your run. Your run creates its own allowance and its own mandates.

### Prerequisites

- Node.js 22.12 or newer and the Level 2.3 install (`npm ci`) done.
- Internet access to the RPC, `https://soroban-testnet.stellar.org`, and to the npm registry.
- Access to the Friendbot service. The SDK asks the RPC for its address with `getNetwork`. On 2026-12-30 the RPC returned `https://friendbot.stellar.org/`. Allow that endpoint too.
- **The Demo Identity code must still be live on Testnet.** The runner never uploads that one module.
  - Codes are shared by hash, so your run uses the code uploaded in U1 (`16d7c3a9…`). Uploading code requires no special rights. The run instantiates new contracts from it and never touches ours.
  - On 2026-12-30, all four codes were live through ledger 6,619,419 or later, about **2027-01-05 03:46 UTC**. This is not guaranteed: a Testnet reset can remove them earlier. While the codes are live, your run reuses all four codes and uploads nothing.
  - **The runner funds the six accounts first and checks the codes afterwards.** If the Demo Identity code is absent, the run stops with `STOP: code demo_identity confirmed in U1 is absent from Testnet: stop, no upload, nothing sent`. The runner then sent no transaction of its own, but Friendbot has already funded six throw-away accounts with test XLM.
  - If a code is archived rather than absent, the first simulation that needs it reports that a restore is required, and the run stops with `STOP: restore required: stop`.
  - Once the code is archived, someone must restore it before your run can use it. If it has disappeared, it must be uploaded again. An extension (`stellar contract extend --wasm-hash`) only applies to an entry that is still live. This project has not demonstrated restore, extension or re-upload.

Nothing needs configuring. The runner has the RPC URL fixed and refuses any network whose passphrase is not Testnet's.

### Run

From `scripts/testnet-runner/`:

```sh
node mandate.cjs run --confirm "TESTNET ONLY WITH NEW IDENTITIES" --scenario revocation \
  --mirror "$HOME/mandate-testnet-mirror" --out ./run-revocation
node mandate.cjs verify ./run-revocation/evidence.json
```

- `--confirm` must be exactly that phrase. Without it the runner refuses to write anything.
- `--mirror` is a persistent directory **outside** the run directory. Reuse the same one for every run. It holds the journal that prevents duplicate submissions.
- `--out` must not exist yet.
- Optional: `--pause-before-revoke` stops before the revocation and prints the digests of Ember's pre-signed order, so a third party can record them first. It was not used in the reference run.

### What the run does

| Phase | Steps | Kind of evidence |
|---|---|---|
| Accounts | Funds deployer, issuer, holder, Nova, Ember and relayer through Friendbot. Atlas Fund and Vega are recipients that never sign. Keys exist only in memory. | Friendbot |
| Verify contracts | Loads the four Wasm from `wasm/` and refuses any whose SHA-256 differs from the v2 package. Reuses each code already on Testnet and uploads only Gate, Executor or Token if absent. | Ledger (uploads only) |
| Deploy | Creates 4 new instances, in the order Identity → Gate → Executor → Token. The IDs are computed in advance from your deployer and a per-run salt. The runner then reads the Gate configuration and the Token wiring. | Ledger |
| Bootstrap | Marks holder, Atlas and Vega eligible, mints 1,000 MDA to the holder and approves 400 MDA for the Executor | Ledger |
| Mandates | `issue(1)` for Nova and `issue(2)` for Ember, each with cap 200 and payee Atlas. It first checks in simulation that issuing without the issuer is refused. | Ledger, and a simulation |
| Payments | Nova pays 50, then Ember pays 50, through the Executor and the relayer | Ledger |
| Ember's prepared order | Ember signs a 50 MDA order for sequence 1. The runner checks the signature against its own preimage with `node:crypto`. The order passes an enforcing simulation while M-02 is active, and a one-bit-forged copy is refused. | Run record |
| Selective revocation | The holder calls `revoke(2)` | Ledger |
| Prepared order after revocation | The runner simulates the same signed order and expects Gate #10. It is **not submitted**. | Simulation, run record |
| Nova pays 50 again | Nova settles after the revocation | Ledger |
| Final state | Reads balances, allowance and both mandate states from Testnet and requires 850 / 150 / 250 / 100 / 50 / 2 / 1, with only Ember revoked | Ledger state |
| Other refusals | Over the cap (Gate #12), another recipient (Gate #9) and a missing agent authorization, all in simulation | Simulation |

**Expected result**

- **`run` prints one line per transaction**, such as `SUCCESS revocation:issue_1  ledger … <hash>`.
- **It ends with two lines:**
  - `PASS revocation: holder 850 atlas 150 allowance 250 nova 100 ember 50`;
  - `DONE. <path>/evidence.json`.
- **The confirmation line comes from `verify`.** `revocation: N transactions and final state confirmed [850, 150, 250, 100, 50, 2, 1]` is printed by `verify`, not by `run`. Its absence from the `run` output is normal. Do not run the journey again because of it.
- **N should be 15** while all four codes are live: the reference run had 18 because it uploaded three codes. A 15-transaction run has not been demonstrated on Testnet. It is the same path, minus the three uploads.
- **Run `verify` soon after the run.** It compares your run's live state. Your own allowance is valid for 50,000 ledgers after the bootstrap (about 69 hours), and the RPC keeps your transactions for about 7 days.
- **Your values are new.** Your instances, accounts and hashes differ from the reference run.

### Safety limits (unchanged)

The runner enforces these limits itself. They are not settings.

**Testnet only**

- It refuses a network that is not Testnet.
- It never sends a transaction that is meant to fail.

**Caps**

- At most 18 submissions in the revocation journey.
- At most 10 test XLM of fee per transaction, and at most 60 test XLM in total.
- Each transaction has a 30-ledger validity window.

**Before signing and before sending**, it re-checks:

- the network;
- the source sequence;
- that the write footprint is untouched;
- that the window has at least 6 ledgers left;
- that the last read is at most 15 s old.

**Journal.** The hash and the window are written to the run journal and the mirror before signing. A `send_started` record follows, before the single submit call.

### Errors and interruptions

- **`STOP: <reason>` with exit code 1.** The run halted on a check and resends nothing. Read the reason.
  - A stop before any upload or deploy leaves nothing open. Examples are a missing Demo Identity code, a wrong network or a stale read.
  - Friendbot funding may already have happened (see the prerequisites).
- **Uncertain submission** (timeout, unexpected answer or process killed after `send_started`). Do **not** rerun. Run the read-only recovery:

  ```sh
  node mandate.cjs reconcile "$HOME/mandate-testnet-mirror"
  ```

  It closes an attempt only when it can prove one of two outcomes:
  - `confirmed`;
  - `not_included`: a NOT_FOUND at least 5 ledgers after the window, with history covering it and the sequence and effect unchanged.

  Otherwise the attempt stays `pending`. While an attempt is open, the runner refuses a new run on the same mirror.
- **Leftover `LOCK` in the mirror.** A process died. Run `reconcile` first. Remove `LOCK` only after no attempt is pending.
- **There is no resume.** Keys exist only in memory, so a new run starts from new accounts and new instances. The abandoned accounts hold only Friendbot test XLM.
- **`STOP: restore required: stop`, or the code is absent.** See the prerequisites. The run stops, and nothing was sent for that step.
- **`verify` fails later.** Your allowance has expired, or the RPC history window has passed (see [Time limits](#time-limits)). Neither means that the run failed.

### Not covered by this guide

- **The U1 upload.** It used a private, custody-controlled operator procedure that is not published. A new evaluator does not need it while the Demo Identity code is live.
- **The control scenario on Testnet.** The runner has `--scenario control`, but it has not been run on Testnet. Its results come from local tests only.
- **Keeping the reference entries alive.** Extending or restoring entries is a write, and this guide does not do it.

---

## Reference results

**The approved run**

| | |
|---|---|
| U1 | 2026-12-29T03:45:56Z |
| R3, revocation only | 03:55:55Z to 03:59:31Z |
| Runner | `scripts/testnet-runner/mandate.cjs`, SHA-256 `96714b6b1bd6aa76be90581aea48ce15b65bb70ddd1475d4f85e81b672e8055e` |
| Run record | `evidence/testnet-revocation/evidence.json`, SHA-256 `6f2fb82e3a62f54a45d77ff9f6922ec928d80a94ba40ff819f85026b195ff048` |
| Dated observation | `evidence/testnet-revocation/observation-6522254.json`: the public RPC's answers collected from 2026-12-30T12:48:56Z over ledgers 6,522,254 and 6,522,255. The name gives the ledger where the capture started. |

**Ledger transactions (19 = 1 + 18, all `SUCCESS`)**

| # | Step | Transaction | Ledger |
|---:|---|---|---:|
| U1 | upload Demo Identity code | [`ea3bde18…`](https://stellar.expert/explorer/testnet/tx/ea3bde18b5975ab5cda5960c178853c0a0f905599c06debb89aced12cd9d7ec6) | 6498460 |
| 1 | upload Mandate Gate code | [`c69c6428…`](https://stellar.expert/explorer/testnet/tx/c69c6428a2d6de9cb39b4b8db1ee2ab819515a409957ec79b9d8e5280c94bde6) | 6498587 |
| 2 | upload Executor code | [`186ccac5…`](https://stellar.expert/explorer/testnet/tx/186ccac591f559866306228822e820a096a295e31681918e6970fb3bb9da2017) | 6498589 |
| 3 | upload RWA Token code | [`a6e8a8a2…`](https://stellar.expert/explorer/testnet/tx/a6e8a8a221459047f3d8895cc6e0cd073663c16c4036d7c4556b886522aa5d13) | 6498591 |
| 4 | deploy Demo Identity | [`a09072ff…`](https://stellar.expert/explorer/testnet/tx/a09072ffb2f6bce1c4333505249bdddfeb376efd48e7a164199afa6155e1cd01) | 6498592 |
| 5 | deploy Mandate Gate | [`d43d315c…`](https://stellar.expert/explorer/testnet/tx/d43d315c6b233a07fe1bcde436506024700b046ad8f277f5780961dded229ac4) | 6498594 |
| 6 | deploy Executor | [`87deef1c…`](https://stellar.expert/explorer/testnet/tx/87deef1c21fbf961eeeb48396cc1f07274533110cccdd81b83b30b162791d569) | 6498596 |
| 7 | deploy RWA Token | [`5ae1d974…`](https://stellar.expert/explorer/testnet/tx/5ae1d97495a719fc5e2153b650773f3ff0dbcbe87d31bfe9a02b3456b4dda097) | 6498598 |
| 8 | holder eligible | [`b641f554…`](https://stellar.expert/explorer/testnet/tx/b641f5542cfb467cd827b4514610cb516acf7a8bf73e610ec67d561674df3661) | 6498600 |
| 9 | Atlas eligible | [`e1b53d81…`](https://stellar.expert/explorer/testnet/tx/e1b53d81f9b9475b4b7540e5def56cfb00630c38f11ed1b2107c8c2ee72cae64) | 6498602 |
| 10 | Vega eligible | [`578710d0…`](https://stellar.expert/explorer/testnet/tx/578710d0399647bb3d2a45db2fb9221407ba0e86d62c1f080cae9036097c99a0) | 6498604 |
| 11 | mint 1,000 MDA | [`82302e07…`](https://stellar.expert/explorer/testnet/tx/82302e0730b1f1e10e9425e522797068da1c83143480caae602ea40bc147c881) | 6498606 |
| 12 | approve 400 MDA | [`c3649fbd…`](https://stellar.expert/explorer/testnet/tx/c3649fbdbf0928049706423dc7abed3bfe4576d9eede1dd638b82dc4cbb9f0b8) | 6498608 |
| 13 | issue M-01 (Nova) | [`039c8eaa…`](https://stellar.expert/explorer/testnet/tx/039c8eaae1a9ed5aad4566198145c36e3194be1af1a54574b7c4d1c00e7ae8b1) | 6498610 |
| 14 | issue M-02 (Ember) | [`d5b28a39…`](https://stellar.expert/explorer/testnet/tx/d5b28a39c05e1a521a0dfee4c469eddae9ecbd062310cb6e758418dc62568ae8) | 6498612 |
| 15 | Nova pays 50 | [`08fdf51e…`](https://stellar.expert/explorer/testnet/tx/08fdf51e06a3f4bcf5706c96adb6de7c6056d6055e3f649b907168a60d11dc7c) | 6498614 |
| 16 | Ember pays 50 | [`fe232b8b…`](https://stellar.expert/explorer/testnet/tx/fe232b8bddb340072709002a6a5f1e5fb8af6c28664e356d3e7b6f7754e63027) | 6498616 |
| 17 | revoke M-02 | [`77088cc9…`](https://stellar.expert/explorer/testnet/tx/77088cc922878669c32a077d4ddf18e684ce0d92d49cb2a3c9a18644cf833eb0) | 6498619 |
| 18 | Nova pays 50 again | [`46227bd5…`](https://stellar.expert/explorer/testnet/tx/46227bd5dda29c1d769762975d6983a6b3ab5aa9f7cd2aededc83b050598be93) | 6498621 |

U1 uploaded code only. It is not a contract instance. The four instances were created in steps 4 to 7.

The dated observation stores U1 by status and ledger only, without its envelope, result or metadata.

**R3 fees.** 36,899,183 stroops (3.6899183 test XLM) in total, with a largest single fee of 16,390,174 stroops. U1 is not included.

**Final state at the end of the run (ledger 6,498,621)**

| Item | Start | End of run | On the ledger? |
|---|---:|---:|---|
| Holder balance | 1,000 MDA | **850** | yes. Re-read from contract state by the reviewer, and in the dated observation (state reads at ledger 6,522,255) |
| Atlas Fund balance | 0 | **150** | yes, same |
| Executor allowance | 400 | **250** | yes, same. It reads 0 from ledger 6,548,607, when the allowance expires |
| Nova, M-01 | 0 spent | **100** spent, seq 2, active | yes, same. Nova kept operating after the revocation. The grant expired after ledger 6,500,606 |
| Ember, M-02 | 0 spent | **50** spent, seq 1, **revoked** | yes, same. The grant expired after ledger 6,500,606 |
| Ember's prepared order | — | refused, Gate #10 | **no**, simulation recorded by the runner only |
| Control scenario | — | 800 / 200 / 200 / 100 / 100 | **no**, local tests and browser only |

**Review.** An internal reviewer (Codex-A) re-read all 18 R3 transactions and the final state from Testnet. This was not an external audit. See [TESTNET-RECEIPTS.md](TESTNET-RECEIPTS.md) and the [evidence register](TESTNET-EVIDENCE.md).
