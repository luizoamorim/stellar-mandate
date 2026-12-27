# Mandate interfaces v2 (TASK-005)

**Current.** The four contracts of TASK-004, with the Gate events added. Status: local only and pending independent review. Nothing here has been deployed or validated on a network.

| Artifact | Bytes | SHA-256 | Change from v1 |
| --- | ---: | --- | --- |
| `mandate_gate.wasm` | 15 174 | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` | +3 events |
| `executor.wasm` | 3 473 | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` | none (same bytes) |
| `rwa_token.wasm` | 12 218 | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` | none (same bytes) |
| `demo_identity.wasm` | 2 202 | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` | none (same bytes) |

The functions, types, errors, authorizations, deployment order and salts are those of v1 (`docs/TASK-004-CONTRACT-INTERFACES.md`). This version adds the events below. The full v2 description is in `docs/TASK-005-CONTRACT-INTERFACES.md`.

## Gate events (schema `v = 1`)

The Gate emits them, and only the Gate. Topics are `[event name (Symbol), mandate id (u32)]`. Data is a map (`data_format = map`) with the schema version `v` and the minimum fields listed. The payload carries no addresses, credentials, nonces, signatures or identity data.

| Event | Emitted | Data (`map`) | Reconciliation |
| --- | --- | --- | --- |
| `mandate_issued` | After `issue` creates `Grant(id)` and `State(id)` and extends their TTL | `v: u32`, `expires: u32` | One per id |
| `mandate_revoked` | Only on the `revoked: false → true` transition. A repeated revoke emits nothing. | `v: u32`, `seq: u32` (sequence at revocation) | Present if and only if `State.revoked` |
| `mandate_executed` | After the transfer hook writes `State(id)` | `v: u32`, `seq_after: u32`, `amount: i128` | `seq_after` runs from 1 to `State.seq` with no gaps; the sum of `amount` is `State.spent` |

Guarantees validated locally, natively and in Wasm (`integration-tests/tests/events.rs`):
- **One event per transition:** each confirmed transition produces exactly one event.
- **No events on failure:** a negative, a repeated revocation, a reverted root (SP-8a) or a reverted sub-call (SP-8b) confirms no event. A retry confirms exactly one.
- **Order:** in an `execute`, `mandate_executed` comes before the token's `transfer` event, because the hook runs before the token emits.
- **Indexing:** deduplicate on (contract, `mandate_executed`, id, `seq_after`), or on the network position (ledger, transaction, event index). The tests check filtering by id, cursor pagination, idempotent ingestion and reconciliation with `State`.

For the indexer:
- Record the network, contract, transaction hash, ledger and event index from the transaction metadata; they are not repeated in the payload.
- Read `i128` as `bigint` or as a decimal string.
- Count only events from successful transactions; diagnostic events from failed calls are not emitted.
- Read the parties (agent, principal, payee) through `grant(id)` when needed.
- The `id` is public and links to the Grant: correlation is not anonymity.

Other events, unchanged:
- token: `mint`, `approve`, `transfer`, `compliance_set`, `identity_verifier_set`;
- identity: `eligibility_changed`.

## Cost of the events (local metering, not network fees)

Same fixture and sequence, v1 compared with v2 Wasm (`integration-tests/tests/resources_events.rs`):

| Operation | Instructions | Event bytes | Writes | Estimated fee |
| --- | ---: | ---: | ---: | ---: |
| `issue` #1 (code and instance TTL first extended) | +15 554 (+0.95%) | +140 | +0 | +2 186 553 |
| `issue` #2 (same expiry, recurring) | +15 554 | +140 | +0 | +695 |
| `execute` | +40 415 (+1.00%) | +180 | +0 | +907 |
| `revoke` | +21 254 (+2.16%) | +136 | +0 | +680 |

The larger first-`issue` difference is rent on the larger Gate code (+1 462 bytes), paid when the code TTL is extended for the first time. See `docs/TASK-005-IMPLEMENTATION.md` §7.
