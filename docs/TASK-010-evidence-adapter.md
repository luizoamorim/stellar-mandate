# TASK-010 (offline) — Evidence adapter for `mandate.testnet.feed/v1`

Status: **offline, approved.** The adapter implements the data contract published by the TASK-007 Testnet tooling. It is covered by isolated tests and **does not enable any public display** of real or fictional evidence. With no feed (the current state), or with the empty feed, the page is exactly as before. The delivery reader for C-01 is described in [`TASK-010-delivery-reader.md`](TASK-010-delivery-reader.md), and the distribution in [`TASK-011-web-distribution.md`](TASK-011-web-distribution.md).

## Contract consulted (read-only)

TASK-007 Testnet tooling, branch `feat/task-007-testnet-infrastructure` (files not yet committed at base `97a9c6a`):

| Source | Use |
|---|---|
| `docs/TASK-007-FEED-INTEGRATION.md` | The consumer rules (validate before display, never derive from `expected_result`, a badge per class, coverage ≠ success, pre-signature ≠ execution, ordering alerts, decimal strings, canonical links, isolation) |
| `docs/TASK-007-DEPENDENCIES.md` | C-01…C-08 for the frontend |
| `infra/testnet/schema/feed.v1.schema.json` | Vendored byte-identical as `web/data/contracts/mandate.testnet.feed.v1.schema.json` |
| `infra/testnet/examples/feed.empty.json`, `feed.fixture.json`, `feed.public.fixture.json`, `feed.complete.fixture.json`, `feed.public.complete.fixture.json` | Vendored byte-identical under `web/tests/fixtures/task-007/` (tests only) |
| `infra/testnet/public/feed.v1.json` and its `.sha256` | Vendored as `public.feed.v1.json` (tests only). This is the **real** public file, empty: `projection: public_confirmed`, `feed_kind: empty`. It is a different document from the example `feed.empty.json` (technical, no `projection`), with a different hash |
| `scripts/testnet/mandate_testnet/evidence.py` (`validate_feed`, `_observed`, `_ordering`, `_order_binding`, `_summarise`, `public_projection`) and `sanitize.py` (`find_sensitive`) | Semantic rules, ported to JavaScript |

**The contract moved three times.**
- On 24/12 at 19:18–19:20 the schema and examples gained optional `projection`, `profile`, `salt_namespace`, `plan_sha256` and `last_corr`, plus a public fixture (v1 policy: “only optional fields”).
- On 25/12 at 12:04 the producer fix regenerated the examples (fixture deployment hashes only) and added the two complete fixtures. The schema did not change.
- On 26/12 at 17:47 (TASK-007 Phase 2 R2) the producer regenerated the four fixture examples for its namespace correction. Only the fixture deployments changed: `salt_namespace` went from `v1-fixture` to `v2-fixture`, together with the values derived from it (the four contract ids, their explorer URLs and `manifest_sha256`). Scenarios, steps and evidence are identical. The schema, `feed.empty.json` and the public file did not change.

The adapter follows the **snapshot re-synchronised in R2.1 from the 26/12 17:47 output**, after a field-by-field comparison with the previous copy. Hashes are pinned in `tests/feed-v1.test.mjs` and `tests/feed-v1-r1.test.mjs`:

| File | SHA-256 (snapshot 26/12 17:47) | Previous (25/12 12:10) |
|---|---|---|
| `mandate.testnet.feed.v1.schema.json` | `87d547a0789a16599cabf34f6f94c5179fe62b5c95dfdff0a825656cf0ed2900` | unchanged since 24/12 |
| `feed.empty.json` | `231115c044e3e8dd3d8d0253f02ba7cd78084bbb1d0f28f37a8cebf693bc2cc9` | unchanged |
| `feed.fixture.json` | `5946c3bbf87387ccdaaae8681a4ce0d00e6d2fde1d5d32ac31163d7d3c3e823c` | `1c7fde52…a00a` |
| `feed.public.fixture.json` | `09e42c458368a9b6e6f2e7b55c82b0921789a7165565da582c23e90ae1733378` | `190bbc83…2905` |
| `feed.complete.fixture.json` | `490d185301798566976573bf7475f1aebf3c8112a0d062e678f5ca350e006916` | `6b8a982c…08db` |
| `feed.public.complete.fixture.json` | `a7a7b5d9cff7695e14c9946c89d2f220a20a3745da4e602af5da819491e858c1` | `8249d8eb…3917` |
| `public/feed.v1.json` | `dcd23a42e4258392c465416b84516bc8f3e5956578a28c3c2771ac1ff7a8444e` (matches its `.sha256`) | unchanged |

The producer's C-01 delivery vectors (`infra/testnet/examples/delivery/`, 22 cases) are vendored too, under `web/tests/fixtures/task-007/delivery/`; see [`TASK-010-delivery-reader.md`](TASK-010-delivery-reader.md#shared-delivery-vectors-22-cases).

The integration document (§1.1 and §5) now describes `projection: public_confirmed`, the delivery proposal and the R1 correction.

## Architecture

```
web/js/adapters/schema-lite.js   JSON Schema subset used by v1; unknown keyword = fail closed
web/js/adapters/feed-v1.js       validateFeedV1 (schema + every producer rule), stageOf, feedView, findSensitive
web/js/adapters/external.js      production boundary: SUPPORTED_SCHEMAS, PUBLIC_DISPLAY=false, no source configured
web/js/adapters/testnet-format.js  legacy format check for the (empty) manual slot
web/js/evidence.js               registry the UI uses; externalEvidence() never exports the feed view
```

`js/engine.js` (the simulation) imports none of these, and a test checks that. The local Rust test report is a separate source.

## The five stages

| Stage | Feed classes | What it proves | Proof shown later |
|---|---|---|---|
| `simulation` | `local_simulation`, `network_simulation` | Nothing was sent (local model or RPC simulation) | none |
| `prior_authorization` | `offchain_authorization` | Signed off-chain; never an execution | `signature_expiration_ledger` only |
| `submission` | `pending_or_unknown` + `submitted_unconfirmed`; `submission_rejected` | Sent and acknowledged, unconfirmed; or refused before inclusion | `submission_tx_hash` as a reference, **no link** |
| `uncertain` | `pending_or_unknown` + `submission_uncertain` | Sent, no answer (timeout, transport) | `submission_tx_hash` as a reference, no link |
| `terminal` | `transaction_succeeded`, `transaction_failed` | Confirmed in a ledger (`rpc:getTransaction`) | `tx_hash`, `ledger`, canonical `stellar.expert/explorer/testnet/tx/<hash>` |

Badges for the seven classes and labels for the five stages exist in EN and PT (`feed.badge.*`, `feed.stage.*`), following C-04. They are not rendered in this build.

## Validation (ported from `validate_feed`)

**Schema.** Full v1 schema: `additionalProperties: false`, enums, patterns, required fields, the new optional fields.

**Semantics.** Each of these is recomputed and must agree with the feed:

- **Step and evidence:**
  - the executable flag and the expected result match the operation;
  - results are allowed for their class, and `rejection_category` appears only (and always) on rejections;
  - transaction fields appear only on terminal classes, with the canonical link;
  - submission status matches the class, and there is no after-state for unconfirmed classes;
  - the evidence's actor, mandate and sequence are the step's;
  - `matches_expectation` is derived;
  - `observed` is the latest attempt, then the strongest class.
- **Derived fields:** `ordering_verified` and `order_binding_verified`; scenario `status`, `coverage` and `expectation` (with the public-projection variant); `provenance_summary`; `feed_kind`.
- **Deployments and scenarios:**
  - contract StrKeys with checksum and canonical links, and four roles for a complete deployment;
  - network evidence only on a verified or bootstrapped run;
  - `run_id` and `isolation` only with network evidence;
  - `local_only` scenarios carry no network evidence;
  - a public projection carries only terminal classes.
- **Fixtures and sensitive data:** fixtures are refused unless explicitly allowed. The sensitive-data scan checks secret seeds, credentials in URLs, secret query parameters, auth headers, labelled secrets and mnemonics, bare mnemonics and personal paths.

**Also ported in R1:**
- off-chain classes are derived from present observations only: a complete public projection with a pre-signed order has no off-chain observation;
- the dangling-reference rule: `observed` naming a missing entry is refused;
- structural object comparison (`jsonEqual`): key order ignored, list order significant, no type coercion, a null key ≠ an absent key;
- any internal failure is a refusal: `validateFeedV1` and `evaluateExternal` never throw.

**Not ported:** `spec_problems` (comparison with `scenarios.v1.json`, which the feed does not ship) and the producer's error map. Both are producer-side checks.

## What the boundary does today

| Input | Result |
|---|---|
| no source (`configuredExternalSource() === null`, the production state) | `not-configured`; page unchanged (“Not available”) |
| other `schema_version` (v0, v2, missing) | `rejected: unsupported-schema` |
| valid **empty** feed (the example, or the real public file) | `empty`; nothing to show; page unchanged |
| **fixture** feed (technical or public) | `rejected`, in production, whatever options are passed. Only test code calls `validateFeedV1(..., { allowFixtures: true })` (`tests/feed-v1*.test.mjs`, and `tests/delivery-cases.test.mjs` for the producer's “with fixtures” column) |
| valid **real** feed (none exists) | `accepted-not-displayed`, `displayable: []`, `eligibleForPublicDisplayLater` only for `projection: public_confirmed` |

The export (`mandate-simulation.json`) reports `evidence.external = { status, supportedSchemas: ["mandate.testnet.feed/v1"], publicDisplay: false, displayable: [] }`. The feed view is never exported.

## Tests

`web/tests/feed-v1.test.mjs` (12 tests), `web/tests/feed-v1-r1.test.mjs` (11 tests) and `web/tests/adapters.test.mjs` (updated). The first two cover:

- snapshot hashes;
- the empty feed changes nothing;
- fixtures are refused by every production entry point;
- both fixtures validate in isolation, and the public one only as a public projection;
- the five stages, including an uncertain variant;
- only the terminal stage carries a ledger proof;
- facts never come from `expected_result`;
- 15 inconsistent feeds are each rejected with the right rule;
- mismatch and ordering alerts;
- C-05 mapping;
- EN/PT badges;
- the sensitive-data scan is clean on the vendored feeds;
- R1: the complete public projection validates, and no proof is attributed to the removed pre-signature (C.3/D.2 `observed` null, bindings null);
- R1: key order in every document, the dangling reference and a hostile input are each refused without an exception.

A differential run against the producer's `validate_feed`, read-only, agreed on 30 of 30 documents: originals, key permutations, dangling references, projection and state changes.
In the browser suite (`r3`), all 36 journeys check that the page never requests a feed, schema or fixture, and that the Testnet section stays “Not available”.

**Expectations changed on purpose (3 unit tests).** The R2 tests “no schema is supported yet”, “a parsed document is never displayed” (generic injected adapter) and “a malformed document is rejected” were written before a stable contract existed. They now assert the same intent against the real v1 contract: only v1 accepted, nothing displayed, malformed input rejected.

## Remaining dependencies

| ID | Owner | Needed before showing anything |
|---|---|---|
| C-01 | TASK-007 producer, frontend | Path approved: `./public/testnet/current.json` and `./public/testnet/feeds/feed.v1.<sha256>.json`. The frontend reader is implemented offline and inactive ([`TASK-010-delivery-reader.md`](TASK-010-delivery-reader.md)). The producer's delivery check now refuses the same cases (raw bytes, exact metadata), verified offline against the producer's own delivery |
| Public display decision | Coordination | Turn on `PUBLIC_DISPLAY` and write the rendering (badges, alerts, coverage ≠ success), accepting only `feed_kind: real` + `projection: public_confirmed` |
| Contract sync | TASK-007 producer, frontend | Re-sync the snapshot and the pinned hashes on each contract update. Done in R2.1 for the 26/12 17:47 output (four fixtures, plus the 22 delivery vectors); the next producer change needs the same reviewed re-sync |
| C-05 naming | — | Settled. The TASK-007 table now reads `ineligible → recipient_ineligible`, with `issuer` as the actor and never a reason. The frontend mapping already followed this, and a test asserts that `issuer`, `suspend`, `reinstate` and unknown reasons stay `inconclusive` |
| Network deployment | TASK-007 (P2-IDENTITIES, P2-ONLINE, I-01–I-03, R-04, E-01) | No real evidence can exist before an authorized deployment |
| Static texts | Frontend | Update “Not available / no Testnet deployment” only after a confirmed deployment |
