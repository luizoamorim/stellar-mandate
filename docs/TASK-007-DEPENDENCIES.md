# TASK-007 · Dependencies and decisions

The identifiers below appear in `infra/testnet/deploy-plan.json` (`blocked_by`), `identities.json` and `scenarios.v1.json`. There is also an operational blocker, `P2-IDENTITIES`: the identities are created only once authorized.

## Release status · 27 December 2026

This update applies to the integrated source at `d787a5b`. It takes precedence over the dated records below. The deployment plan in that revision still controls which operations can run.

- **I-01.** The contracts, deployment tooling and demo are integrated. Local rebuilds reproduced the four v2 Wasm files. The plan still lists I-01 in `blocked_by`. Changing that restriction requires a separate decision.
- **C-01.** The producer and the web reader agree on the offline delivery cases. The reader remains inactive and the public site excludes it. The demo shows a browser simulation. It does not display Testnet evidence.
- **I-04 and I-04-W.** Recovery controls are integrated. I-04 still blocks uploads. The submission path must record the validity window before dispatch to resolve I-04-W. A missing terminal response is insufficient to prove that no submission occurred.
- **Network status.** Read-only health observations on 27 December reported protocol 30. The four Wasm modules target protocol 28. Contract execution on this network remains unverified. Network writes are disabled.

Section 0000 records the recovery change. Section 000 records the phase 2 R3 position on 26 December. Sections 00 through 3 preserve earlier decisions and may refer to work completed since then.

Status legend:

- **Decided:** confirmed by the project owner.
- **Recommended:** adopted as the technical default after independent review. It still needs confirmation and does not authorize any operation.
- **Pending:** depends on another work track or on a decision.

Sources: the project owner's decisions at the start of round R1; section 8 of the independent review of the phase 1 tooling (verdict `PASS_OFFLINE_WITH_CONDITIONS`), an internal AI-assisted review that is not distributed, whose items are recorded in the tables below; and the TASK-004 implementation plan. That plan is a proposal, not the final ABI. The final ABI is in [TASK-004-CONTRACT-INTERFACES.md](TASK-004-CONTRACT-INTERFACES.md).

Summary (after TASK-004): 27 items. **5 are decided** (D-01, D-03, D-08, D-10 and A-02, now delivered), **5 were delivered by TASK-004 and are under review** (A-01, A-03, A-04, A-06 in part, A-08), **14 are recommended** and **3 are pending** (A-05, A-07, C-01). Integration added 6 blockers (I-01, I-02, I-03, R-04, E-01 and P2-ONLINE), on top of the existing P2-IDENTITIES.

## 0000. I-04 remediation (27/12/2026, branch `fix/task-007-i04-recovery`) · supersedes §000 for I-04

This section records the change to I-04 at the time of the recovery review. For subsequent integration work, see the release status above. Details in [TASK-007-I04-RECOVERY.md](TASK-007-I04-RECOVERY.md).

| ID | Status | What the remediation did | What still depends on whom |
| --- | --- | --- | --- |
| I-04 | Open, **still an explicit blocker of the uploads**. The offline correction passed independent review and is merged into this tree. | Acknowledgment bound to the attempt (run, step, attempt, start, hash; `binding: attempt/v1`). A new attempt of the same step never inherits an acknowledgment, and a repeated `RUN_ID` does not cover it (the attempt token is required). Old (run, step) entries cover nothing. Evaluation at creation, at resume **and before every write**. Durable `submission` marker (`not_started` → `started` before the CLI starts): an interruption before it is provably harmless and is repeated, after it the attempt is uncertain. `deploy abandon` (the run never resumes or writes again, and nothing is resolved) and `deploy uncertain` (tokens). The schema accepts the `NOT_FOUND` observation of an `unknown` attempt | **Project owner:** decide whether I-04 leaves the `blocked_by` of the uploads. **I-04-W (network):** a submission path that records the validity window before sending. Without it, `not_submitted` remains unreachable, and an attempt with no hash or no terminal response can only be left by abandoning the run and using a new namespace |

## 000. Historical state after phase 2 R3 (26/12/2026) · supersedes §00 at that date

R3 changed only F-03 (F-03-R2), I-04 (the limit for an interrupted `running` step) and the historical reference to R-04 in the comments of the plan and of the error map. The rest of the table is the R2 state, preserved. Details in [TASK-007-PHASE-2-R3-REPORT.md](TASK-007-PHASE-2-R3-REPORT.md).

Project owner's decisions in R2: v2 contracts approved for local integration, events with schema v1, feed `mandate.testnet.feed/v1`, default namespace `v2`, frontend design frozen, C-01 approved and network writes blocked.

| ID | Status | What R2 did | What still depends on whom |
| --- | --- | --- | --- |
| N-01 | **Closed** | A single rule, `pipeline.resolve_namespace`, for prediction, creation, derivation and resume. The plan default is `v2`, with no implicit `v1`, and `v1` is reserved (`salt_scheme.reserved_namespaces`). An existing run always uses its recorded namespace, and an explicit change is refused. A namespace already used by another run on the same network is refused at creation and at prediction. The 4 predicted IDs equal the persisted ones (parity tests) | — |
| R-04 | **Closed** | Independent contract review: TASK-004_FINAL `PASS` and V2_PACKAGE_FINAL `PASS`. Removed from the uploads in the plan (revision `phase-2-r2-offline`). In R3 the plan comment (revision `phase-2-r3-offline`, same 68 steps) and the error-map comment no longer describe that review as in progress | TASK-005_R1 and TASK-006_LOCAL remain `PASS_WITH_CONDITIONS` (F-01 delivery logs, F-02 erratum), assigned to the **contracts track**, with no effect on the bytes |
| E-01 | **Decided** | Package v2 (Gate `f7871d1a…`, events v1) in set `task-005`, pin `SHA256SUMS 3cd365e5…` | — |
| I-01 | Open | Bytes verified in both sets | **Branch integration** (project owner, outside this round): workspace, crates, lock and toolchain so that `rebuild_wasm` + `compare_rebuild` produce identical results |
| I-02 | Open | Bootstrap coherence verified offline | **Network + A-05:** dual authorization of `issue`, and the agent with the relayer, in an authorized rehearsal |
| I-03 | Open, **now an explicit blocker of the 4 deploys** | Full ABI (format 2); event format documented; ingestion does not depend on the id format | **Network (authorized simulation):** JSON encoding of structs and names in the constructors (`--cfg`) and invocations, shape of the return values, shape of `getEvents` (`topicJson`/`valueJson`, i128, id/cursor) |
| I-04 | Open, **now an explicit blocker of the uploads** (the first writes) | Conservative handling: without a terminal response the step stays `unknown` and is never resent (not even with `--retry-failed`). The `NOT_FOUND` query is bound to the hash. A new run on the same network is refused while another one has an `unknown` write, unless `--acknowledge-unknown` is recorded in the manifest. The namespace of an abandoned run stays occupied. **R3:** a write left `running` by a run with no live lock (process died during the write) counts as `unknown`; a run with a live lock and a `running` write is a write in progress, refused with no possibility of acknowledgment; the other runs are also evaluated at **resume**, and each acknowledgment is recorded once in the manifest of the run that made it. Limit: the run lock is a file with a pid, valid only on this machine and in this state directory; relabeling to `unknown` still happens when the original run is resumed | **Project owner, before the first write:** approve a proven recovery path (validity window recorded before sending) or explicitly decide the policy for unavailability and abandonment. **Abandoning a run does not undo effects** |
| F-03 | **Closed offline after F-03-R2 (R3)**; continuous ingestion not released | Durable store per (network, Gate): a page is applied entirely or not at all, opaque cursors (equality only), expected generation, idempotent redelivery of the last page, ordering (ledger, arrival), persisted and deduplicated rejections, conflict without effect, revalidation of every proof on restore, single writer, operational input only with a fully validated manifest (plan, plan digest, network, run and manifest digest). **R3:** every update, including the acknowledgment of a redelivery, happens under the lock and starts by rereading the persisted checkpoint (existence, schema, network, Gate, generation, cursor, state digest and byte digest equal to the instance's base); an old base is refused without writing anything and invalidates the instance. A failure **before** the swap advances neither disk nor memory; a failure **after** the swap invalidates the instance. An invalidated instance is used again only after `reload()`, which revalidates everything | **Network (I-03):** confirm the real shape of the pages and of the cursor. **Project owner:** release continuous ingestion only after that |
| C-01 | **Approved; producer ready** | Path `public/testnet/current.json` and `public/testnet/feeds/feed.v1.<sha256>.json` (relative to the site root). Size and SHA-256 over the raw bytes before UTF-8 decoding; exact `generated_at`, `feed_kind` and `projection`; pointer with fixed fields; single writer (lock **next to** the served directory); atomic swap with fsync. Only a valid public projection is delivered. Shared vectors in `infra/testnet/examples/delivery/` (22 cases) | **Frontend:** a pointer reader in the site that follows the delivery rules (same origin, a single `no-store` read, digest check before decoding), without changing the design. The reader is now specified in [TASK-010-delivery-reader.md](TASK-010-delivery-reader.md). **Project owner:** enable `PUBLIC_DISPLAY` only after real, reviewed evidence. Nothing was created in `web/` |
| C-05 | Corrected in the documentation | `ineligible` → `recipient_ineligible`; `issuer` is the actor | **Frontend:** align the translation test before the reader |
| A-05 | Open | — | **Project owner:** G accounts or contract accounts per role |
| A-07 | Open, isolated | Scenario A `local_only` | **Contracts:** an isolated baseline A, if wanted |
| P2-IDENTITIES, P2-ONLINE | Open | — | **Project owner:** authorize the identities; **network:** current ledger for the deadlines |

**Limitations that remain:**

- **Recovery:** the CLI does not record the validity window, so `not_submitted` is unreachable and an uncertain write depends on a terminal response. The strict profile checks the last attempt and the uniqueness of the bindings, without authenticating the RPC source or re-executing historical attempts.
- **Checkpoint reload:** after `StaleCheckpoint`, or after any storage failure that follows the swap, the caller must call `reload()` (or open a new instance) and resume from the persisted cursor. Redelivery of the last page is idempotent. The lock is advisory (`flock`) and local: it protects writers that use this code on the same file system, not manual copies of the file.
- **Indexing:** the real JSON shape of `getEvents`, of the id and of the cursor has not been observed (I-03). The cursor is treated as opaque. A rejection of an event from the Gate itself blocks reconciliation until it is resolved. There is no coordination between two RPC sources for the same (network, Gate): one writer per store.
- **Delivery:** the atomic swap is local. On static hosting, the immutable object must be available before the pointer is published, and caches may serve the previous pointer (reader criterion: `no-store` on the pointer).

**Network** dependencies (each needs a specific authorization; none was executed): read-only preflight, P2-ONLINE, I-02, I-03, I-04 (proof of the window) and every deployment. **Project owner** dependencies: I-01, I-04 (policy), A-05, P2-IDENTITIES, public activation, commit.

## 00. State after phase 2 R1 (25/12/2026) · supersedes the tables below

| ID | Status | What this round did | What still depends on whom |
| --- | --- | --- | --- |
| R-04 | **Closed with conditions** | Independent contract review: TASK-004_R1 `PASS_WITH_CONDITIONS`, V2_PACKAGE_APPROVAL `PASS` (the hashes in section 5 of that review equal set `task-005`) | **Project owner:** authorize re-running the signed paths (ephemeral Ed25519 test keys) so that the contract review can close the condition; until then the uploads stay blocked by R-04 |
| E-01 | **Decided** | Package v2 adopted (Gate `f7871d1a…`, events v1); set `task-005` imported in the official format, pin `SHA256SUMS 3cd365e5…`; E-01 removed from the plan | Nothing (a future v3 would come in as a new set) |
| I-01 | Partial | Bytes integrated and verified (task-004 and task-005); `rust-toolchain.toml` and metadata checked in the binaries | **Branch integration** (project owner): bring the `contracts/` and `crates/` workspace and the lock into this branch, so that `rebuild_wasm` + `compare_rebuild` prove an identical rebuild |
| I-02 | Open | The plan requires dual authorization in `issue` and the relayer as payer; bootstrap coherence verified offline | **Network + A-05 decision:** prove, in an authorized rehearsal, the signing of non-source entries (holder + issuer; agent with relayer) through the CLI flow |
| I-03 | Partial | Full local ABI (format 2) and events; input event format documented | **Network (authorized simulation):** confirm the JSON encoding of structs (`--cfg`, `--m`), snake_case names, shape of the return values, JSON shape of `getEvents` (`topicJson`/`valueJson`, i128) |
| I-04 | **New**, open | `never_signed` removed; `not_submitted` only with a validity window recorded **before** sending | **Infrastructure + network:** the CLI submission path neither fixes nor exposes the transaction validity; until a path records it before sending, every uncertain write is resolved only by a terminal response (`SUCCESS`/`FAILED`) or by abandoning the run (new namespace) |
| A-05 | Open | — | **Project owner:** choose G accounts or contract accounts per role; validate the corresponding wallet or signature (TASK-004/005 validated only Ed25519 contract accounts) |
| A-07 | Open, isolated | Scenario A kept `local_only` (constructor and validator refuse network evidence) | **Contracts:** provide an isolated baseline A, if a network demonstration of A is wanted |
| C-01 | **Proposal ready** | Atomic delivery (`--deliver-dir`, pointer `current.json`, file addressed by digest) + `feed check-delivery`; rules in TASK-007-FEED-INTEGRATION §5 | **Frontend:** confirm the served path, the use of the pointer and the digest check in the adapter; **project owner:** enable `PUBLIC_DISPLAY` only after a real, reviewed run |

**Network access** dependencies (each needs a specific authorization; none was executed): online read-only preflight (`getHealth`, `getNetwork`, `getLatestLedger`), P2-ONLINE (current ledger for `live_until_ledger` and `expires`), I-02, I-03, I-04 and every deployment. Dependencies that need **the project owner's intervention**: R-04 (authorization of the ephemeral test keys for the contract review), I-01 (branch integration), A-05, P2-IDENTITIES, public activation (C-01).

## 0. State after phase 2 (offline)

Sources: the blocker list from the independent review of round R1 (its section 9) and the phase 2 implementation ([TASK-007-PHASE-2-REPORT.md](TASK-007-PHASE-2-REPORT.md)). The tables in sections 1 to 3 below are the record. This table supersedes them.

| ID | Status | What phase 2 did / what is missing |
| --- | --- | --- |
| A-01 | **Integrated (candidate)** | Set `task-004` with the 4 WASM in scope, published hashes, ABI extracted from the binaries and full verification. Missing: R-04, E-01 and the sources for the rebuild (I-01) |
| A-02 | **Closed in the plan** | Arguments `admin`, `cfg`, `gate` and the 6 of the Token, checked by type against the ABI; argv tested with a fake CLI |
| A-03 | Closed in part | MDA, 0 decimals, supply 1000, allowance 400, cap 200 and admin = issuer (read through `admin()`). Missing: the `live_until_ledger` and `expires` window (P2-ONLINE) |
| A-04 | **Closed in the ABI** | `issue` with dual authorization, `revoke`, `move`/`exec` tuples. Missing: assembling the non-source signatures and the relayer (I-02) |
| A-05 | Open | G accounts or contract accounts per role; the Ed25519 contract account used in the tests does not validate external wallets |
| A-06 | **Closed offline** | 17 reads with an expected value; Executor by formal proof (`prove_executor_wiring`), without a fictitious call; allowance validity documented as a parameter (no invented getter) |
| A-07 | Open | Scenario A local only (`profile: local_only`) until an isolated baseline exists |
| A-08 | **Closed offline** | `error-map.v1.json` per contract, mandatory for publication; collision of code 1 (Gate WrongToken × Identity NotEligible) resolved by role |
| C-01 | Open | Destination and delivery of `infra/testnet/public/feed.v1.json` (already with `.sha256`) |
| C-02 | Recommendation confirmed | Nova/M-01/1, Ember/M-02/2, Atlas, Vega; relayer distinct from the agents |
| C-03 | Closed | Strings for i128/u64; `amount_unit` = MDA, whole units |
| C-04 | Closed offline | Seven internal labels; the public only gets terminal confirmation, or an empty feed |
| C-05 | Closed offline | A-08 map connected; `inconclusive` without a demonstrated cause |
| C-06 | v1 kept | Optional additions (`projection`, `profile`, `salt_namespace`, `plan_sha256`, `last_corr`); incompatible changes go to v2 |
| C-07 | Closed offline | Canonical URL and hash binding |
| C-08 | Closed offline | The adapter consumes only the validated public feed (`--public --digest`, facts checked against the model) |
| D-01 | Closed | Gate before Executor; salt convention versioned in the manifest (namespace, label and effective salt) |
| D-02 | Conditional | D.4 on the ledger only with future authorization and terminal confirmation |
| D-03 | **Decided** | Separate relayer; payer distinct from the authorizers. Execution depends on I-02 |
| D-04 | Kept | Atlas and Vega not funded |
| D-05 | **Decided** | Independent instances per scenario (own namespace and run), enforced by the feed |
| D-06 | Closed offline | Raw data, responses and manifests in the private directory; only the confirmed projection is published |
| D-07 | Conditional | `--online` criteria implemented (protocol ≥ 28, sequence, agreement); not executed |
| D-08 | Closed offline | External credentials; aliases checked for existence, without reading them |
| D-09 | Closed offline | Git refreshed before each write; identical commit; clean tree for a real published deployment |
| D-10 | Decided, partial | `rust-toolchain.toml` arrives with I-01; binary metadata checked (rsver 1.100.1, cliver 28.1.0, sdk 28.0.0) |
| D-11 | Confirmed | Simulation, signing, submission, uncertainty and terminal facts kept separate |

## 1. Contracts (TASK-004)

Updated on 24/12/2026 with the implemented ABI (`docs/TASK-004-CONTRACT-INTERFACES.md`, compiled specs). TASK-004 is **under independent review** (R-04): "delivered" means implemented and tested locally by the contracts track, not yet reviewed. Details in [TASK-007-TASK-004-INTEGRATION.md](TASK-007-TASK-004-INTEGRATION.md).

| ID | Status | TASK-004 delivery | Effect on TASK-007 | What is still missing |
| --- | --- | --- | --- | --- |
| A-01 | **Delivered** (under review) | Four `cdylib + rlib` crates (`demo-identity`, `mandate-gate`, `executor`, `rwa-token`); WASM in `evidence/task-004/wasm`; two identical clean builds | Packages, artifacts and expected hashes in the plan; `check_expected_artifacts`, `rebuild_wasm` and `compare_rebuild`; the preflight compares the hashes | I-01 (integration into this branch), R-04, E-01 (events would change the Gate hash) |
| A-02 | **Delivered** (under review) | `Identity(admin)`, `Gate(cfg: Config{issuer, token, executor})`, `Executor(gate)` with `WrongWiring` #902, `Token(issuer, compliance, identity, decimals, name, symbol)` | The four deploys are complete commands; `check_interfaces` confirmed with the real WASM | I-03 (JSON encoding of the struct in the CLI) |
| A-03 | **Delivered** (under review) | `set_eligible` by the admin; `mint` by the issuer with `created`; `approve(owner, spender, amount, live_until_ledger)`; 0 decimals, MDA | `set_eligible` ×3, `mint`, `approve`; admin = issuer (test convention) | P2-ONLINE (`live_until_ledger`) |
| A-04 | **Delivered** (under review) | `issue(id, Mandate{principal, agent, payee, cap, expires})` with holder **and** issuer; `revoke(id)` by the holder, terminal; `move` and `exec` tuples | Concrete `issue_mandate_m01/m02`; scenario correspondence (§6 of the integration document) | I-02 (dual authorization through the CLI), P2-ONLINE (`expires`), E-01 (events) |
| A-05 | Pending | Only Ed25519 contract accounts (AddressV2) validated; G accounts and wallets not | Funding of Nova and Ember kept as an assumption | Exercise the authorizations with G accounts (or decide for contract accounts) |
| A-06 | **Delivered in part** | Views of Gate, Token and Identity; the Executor has no view | 15 reads `--send=no` with `expect_json` | Reading the Executor instance (I-03); today the wiring is guaranteed by the constructor and by the hash |
| A-07 | Pending | There is no baseline without the Gate | Scenario A without deployment | Contract or configuration for an isolated baseline |
| A-08 | **Delivered** (under review) | `GateError` 1–18, `ExecError` 901/902, `TokenError` 4001/4002, OpenZeppelin errors, `IdentityError` 1 | `infra/testnet/error-map.v1.json` (candidate), default in `evidence validate` and `feed build` | Confirm on the first real `transaction_failed` that the code reaches the root |

### New integration blockers

| ID | Blocker |
| --- | --- |
| I-01 | TASK-004 not yet integrated into this branch (workspace, `evidence/task-004/wasm`, `rust-toolchain.toml`) |
| I-02 | Signing of non-source entries through the CLI (`issue` with two authorizations; `execute` with the relayer as source) |
| I-03 | CLI encodings to confirm in the first simulation: JSON struct, snake_case names, JSON return value, reading the Executor instance |
| R-04 | Independent review of TASK-004 (contracts) |
| E-01 | Decision on the Gate events (`mandate_issued`, `mandate_revoked`, `mandate_executed`): changes the Gate hash |
| P2-ONLINE | Parameters that depend on the current ledger: `live_until_ledger`, `mandate_expires` |
| P2-IDENTITIES | Isolated identities, created only with authorization |

## 2. Frontend (TASK-010)

| ID | Status | Point | Proposal |
| --- | --- | --- | --- |
| C-01 | Pending | Feed delivery | Validated static JSON, with version, run, date and hash, copied atomically to the path chosen by the frontend. Today only the empty feed is valid as "real" |
| C-02 | Recommended | Roles, labels and M-01/M-02 | Same as the browser simulator, with the real IDs linked in the feed once they exist |
| C-03 | Recommended | Units and decimals | Decimal strings for values; `expected_final` normalized in R1; `decimals` pending (A-03) |
| C-04 | Recommended | Labels by class, fixture, signature and submission | Table in [TASK-007-FEED-INTEGRATION.md](TASK-007-FEED-INTEGRATION.md) §3; never infer a fact from `expected_result` |
| C-05 | Recommended | Mapping of the simulator codes | `revoked`→`mandate_revoked`, `scope`→`recipient_out_of_scope`, `cap`→`cap_exceeded`, `ineligible`→`recipient_ineligible` (`issuer` is the **actor** of the suspension or reinstatement, never a reason nor a synonym of revocation), only with an observed cause; otherwise `inconclusive` |
| C-06 | Recommended | Schema version | Feed and evidence v1 frozen in R1: only optional additions; a new class, result or status creates v2 |
| C-07 | Recommended (implemented) | Links | Only the canonical Testnet explorer URL, with an id identical to the hash or ID; validated in the evidence and in the feed |
| C-08 | Recommended | Adapter boundary | TASK-010 consumes only the validated feed and refuses an unknown version, an inconsistency, a fixture in production and evidence without a binding |

## 3. Decisions

| ID | Status | Decision | Situation in R1 |
| --- | --- | --- | --- |
| D-01 | **Decided** | Precomputed addresses, asymmetric design, no setter | Implemented: `derive_contract_ids` with the public address, `deploy predict`, `expect` of the ID in each deploy and in the reconcile |
| D-02 | Recommended | Proof on the ledger of the D.4 rejection | Future target, only with specific authorization; until then, show only the observed class |
| D-03 | **Decided** | Who pays for and submits the agents' transactions | Disposable Testnet relayer (`mt7-relayer`, 8th identity, planned and not created); Nova and Ember only sign the `move` entry; the Executor remains the spender and the Gate applies the mandate. Execution depends on I-02 |
| D-04 | Recommended | Fund Atlas and Vega | No, as long as they are only recipients (subject to the ABI) |
| D-05 | Recommended | Isolation between scenarios | Own instances per scenario, with a new `run_id` and a proven initial state; the feed requires a single run per scenario and marks `shared_run`; no public reset |
| D-06 | Recommended (implemented) | Where logs and raw evidence are kept | Outside the tree, in `<private>/state`; only sanitized and reviewed exports may be proposed for versioning |
| D-07 | Recommended | RPC provider | Public SDF RPC, without a secret; a host outside the committed list blocks writes and evidence; the observed network is validated before use (`--online`, not executed) |
| D-08 | **Decided** | Credential storage | `$HOME/.config/stellar-mandate/testnet/` (0700/0600, owner, outside any worktree); no credential in the repository, not even ignored; none created |
| D-09 | Recommended (implemented) | Dirty tree | Writes and real network evidence require `git_dirty=false` and the same commit, including on resume |
| D-10 | **Decided** | Pin Rust, target and CLI in the repository | TASK-004 brings `rust-toolchain.toml` (1.100.1) and the preserved `Cargo.lock`; the preflight checks the pin when the file exists (arrives with I-01) |
| D-11 | Recommended | Interpretation of the truncated passages | Item 2: isolated Testnet configuration with passphrase validation. Item 6: RPC simulation. R1 also formalized acknowledged submission, uncertain submission, refusal before inclusion and confirmation on the ledger. To be confirmed in review |
