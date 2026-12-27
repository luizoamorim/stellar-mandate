# TASK-010 — Delivery reader for the Testnet feed (C-01)

`web/js/adapters/feed-reader.js` reads a feed published under the delivery contract C-01, which the coordination approved. **It is not active.**
- No page module imports it.
- It is not on the distribution include list.
- `configuredExternalSource()` is `null` and `PUBLIC_DISPLAY = false`.
- No evidence directory exists in this repository or in the artifact.

The page shows “Not available”, as before.

## Paths

Relative to the root of the Mandate site, keeping any prefix the site is hosted under:

```
./public/testnet/current.json                    pointer (mandate.testnet.feed-pointer/v1), replaced atomically
./public/testnet/feeds/feed.v1.<sha256>.json     immutable object, named by its own SHA-256
```

The default pointer URL is resolved from the reader module's own URL (`<site>/js/adapters/`), not from the page URL. A site at `https://host/mandate/` therefore reads `https://host/mandate/public/testnet/current.json`, whether the page was opened as `/mandate/`, `/mandate/index.html` or `/mandate/?lang=pt`.

## Contract, in order

Every failure returns `{ status: 'unavailable', reason, detail }`. Nothing partial is returned, there is no fallback to an earlier read, and no state is kept between reads. The function never throws.

1. **Environment.** `fetch`, WebCrypto (`crypto.subtle`, which needs a secure context such as HTTPS or loopback) and `TextDecoder` are available. The reviewed schema is supplied.
2. **Pointer URL.** Same origin as the page, `http(s)`, no credentials, query or fragment, path ending in `public/testnet/current.json`. A request that would leave the origin is not sent.
3. **Pointer.**
   - Exactly one GET with `cache: 'no-store'`, `redirect: 'error'`, `mode: 'same-origin'`, a timeout (8 s by default) and a 4 KiB cap.
   - Status exactly 200, no redirect (also checked on `redirected`, `url` and `type`).
   - Strict UTF-8 with no byte-order mark, then a JSON object with exactly the producer's seven keys:

     | Key | Rule |
     |---|---|
     | `schema` | `mandate.testnet.feed-pointer/v1`. Any other version is refused before anything else |
     | `feed` | exactly `feeds/feed.v1.<sha256>.json` |
     | `sha256` | 64 lower-case hex |
     | `bytes` | integer, 1 … 2 MiB |
     | `feed_kind` | `real` or `empty`. `fixture` is refused here |
     | `projection` | `public_confirmed` |
     | `generated_at` | `YYYY-MM-DDTHH:MM:SSZ` |

   - Optional: when the caller passes `notOlderThan`, an older `generated_at` is refused as a rollback.
4. **Object.**
   - `feed` is resolved against the pointer URL and must stay on the same origin.
   - One GET with `redirect: 'error'` and the same timeout, which also covers reading the body. The immutable object may be cached normally.
   - At most `bytes + 1` raw bytes are read. Size and SHA-256 are compared on those raw bytes **before any decoding**, so a CRLF copy, a truncated object or an object still uploading fails here.
5. **Decoding.** Only after integrity: strict UTF-8 (no byte-order mark) and JSON. `schema_version` must be exactly `mandate.testnet.feed/v1`. `generated_at`, `feed_kind` and `projection` must each equal the pointer, and each mismatch is reported separately.
6. **Validation.** `validateFeedV1` with the reviewed schema, `requirePublic: true` and `allowFixtures: false`.

`loadFeedSchema()` reads the reviewed schema copy with the same transport rules. It accepts it only if its SHA-256 equals the pinned `87d547a0…2900`.

A valid result is still only a candidate. The page boundary (`evaluateExternal`) keeps `displayable: []` while `PUBLIC_DISPLAY = false`.

### Limits of the check

A matching SHA-256 binds the object to the pointer. It does not authenticate the origin, prove ledger inclusion or replace the producer's own validation before publication. That validation compares against the specification, which the feed does not ship, so the browser cannot repeat it. It also checks the public projection and the digest.

### Behaviour by case

| Case | Result |
|---|---|
| Pointer read and the object it names verified | `ok`: the feed, its URL and the pointer metadata |
| Pointer swapped while the object is being read | The single pointer read wins. The object for that digest is used, or the read is `unavailable` if it is gone. The newer pointer is never mixed in |
| Pointer moved back (operator rollback) | The older version is read exactly as published, with its own `generated_at`. The caller can refuse it with `notOlderThan` |
| Pointer published before its object | `http-status` (404) |
| Object still uploading or truncated | `size-mismatch` |
| CRLF copy under the original pointer | `size-mismatch` (29,662 vs 28,592 bytes for the official public file) |
| Same size, different bytes | `digest-mismatch`, before decoding |
| Only the pointer's `generated_at` differs | `metadata-mismatch` (`generated_at`) |
| Pointer v2, feed v2 | `pointer-version-unsupported`, `feed-version-unsupported` |
| Fixture: honest, relabelled pointer, relabelled feed | `fixture-refused`, `metadata-mismatch`, `feed-invalid` |
| Redirect | `redirect-refused` in Node. In Chrome, a refused redirect is a generic network error, so it shows as `transport-failed`; the target is never requested either way |
| No answer, or a body that stalls | `timeout` |
| Missing schema, no WebCrypto, unusable transport | `schema-unavailable`, `environment-unsupported` |

A self-consistent CRLF publication, where the pointer was computed over the CRLF bytes, passes integrity and is then judged on content. The producer never writes CR on POSIX systems: it serialises with `json.dumps`, which emits only LF line breaks.

## Producer alignment (TASK-007, read-only)

The pointer keys and the path format are those of `deliver_feed` in the producer's `evidence.py`.

The independent review found two gaps in the producer's earlier `check_delivery`. Its text reads normalised line endings, so a CRLF copy passed, and it did not compare `generated_at`. The producer revision observed on 26/12 (17:40–17:49 -03) closes both. It now computes size and SHA-256 over the raw bytes before decoding, requires the exact seven pointer keys and compares all three metadata fields. That is the order the reader uses.

**Interoperability, checked offline.** The producer's own `deliver_feed`, imported read-only and writing to a scratch directory, delivered the official public file. Served on loopback, the reader accepted it, and the page boundary kept it `empty` with nothing displayed. Four mutations were applied to that delivery: a CRLF object, the pointer's `generated_at` changed, a truncated object, a missing object. The producer's `check_delivery` and the reader refused each one: `size-mismatch`, `metadata-mismatch` (`generated_at`), `size-mismatch` and `http-status` 404. The writer lock the producer keeps beside the served directory is a hidden file, so a plain static host does not serve it (404).

The only difference is the accepted range of `bytes`. The producer allows 0 and the reader requires at least 1; an empty body is never a valid feed, so both refuse it in the end.

## Shared delivery vectors (22 cases)

The producer publishes C-01 vectors in `infra/testnet/examples/delivery/` (TASK-007 Phase 2 R2, 26/12 17:47 -03, all synthetic). Each case is a directory as it would be served under `public/testnet/`. `cases.json` gives the producer's verdict in production, its verdict with fixtures allowed, and the class of the first problem `check_delivery` reports.

They are vendored byte for byte under `web/tests/fixtures/task-007/delivery/` (44 files). The local `.gitattributes` (`* -text`) keeps the CRLF vector intact. `tests/delivery-cases.test.mjs` pins `cases.json` (`434b14e9…1295`) and a sorted SHA-256 manifest of the 44 files (`bf516426…ccce8`). It then serves every case over a real HTTP server on 127.0.0.1 and reads it with the reader and the global `fetch`.

| Case | Producer (prod. / fixtures) | Category | Reader |
|---|---|---|---|
| `ok-empty` | accept / accept | — | `ok`, then `empty`, `displayable: []` |
| `ok-complete-fixture` | refuse / accept | fixture | `fixture-refused` at the pointer |
| `crlf`, `truncated`, `pointer-bytes-wrong` | refuse / refuse | size | `size-mismatch` |
| `digest-mismatch` | refuse / refuse | digest | `digest-mismatch` |
| `feed-missing` | refuse / refuse | missing | `http-status` 404 |
| `invalid-json` | refuse / refuse | utf8_json | `json-invalid` |
| `invalid-utf8`, `utf8-bom` | refuse / refuse | utf8_json | `encoding-invalid` |
| `meta-feed-kind`, `meta-generated-at` | refuse / refuse | metadata | `metadata-mismatch` |
| `meta-generated-at-type` (`null`) | refuse / refuse | metadata | `pointer-invalid` (`generated_at`), earlier |
| `meta-projection` (`technical`) | refuse / refuse | metadata | `pointer-invalid` (`projection`), earlier |
| `technical-projection` (fixture, `projection: null`) | refuse / refuse | public_validation | `fixture-refused` at the pointer, earlier |
| `pointer-escape` | refuse / refuse | path | `pointer-invalid` (`feed path`) |
| `pointer-missing` | refuse / refuse | pointer | `http-status` 404 |
| `pointer-not-json` | refuse / refuse | pointer | `json-invalid` |
| `pointer-bytes-bool`, `pointer-extra-field`, `pointer-name-sha-mismatch`, `pointer-uppercase-sha` | refuse / refuse | pointer | `pointer-invalid` |

**Agreement.**
- **Production verdict:** 22/22. `cases.json`, the producer's `check_delivery` (run read-only on both its own copy and the vendored copy, with identical results) and this reader agree on every case.
- **Category:** 19/22 are the same class. In the other three the verdict is the same but the reader stops earlier. It checks the pointer values on their own before requesting the object, because in production only `feed_kind` `real` or `empty`, `projection: public_confirmed` and a UTC `generated_at` are acceptable. The producer finds the same problem when it compares the pointer with the feed.
- **Object requests:** every refusal at the pointer stage requests no object, and the test asserts this.

**“With fixtures” column.** The reader has no fixture mode, on purpose. The test checks that column by lifting only the fixture gate in test code: the same raw-byte integrity, strict decoding, metadata and `validateFeedV1` with `allowFixtures: true`. `ok-complete-fixture` is then accepted and the other 21 stay refused, as `cases.json` says.

**Mutations** (scratch copy, one at a time). The 22-case test kills each of these:
- removing the raw size check, the digest check, the BOM refusal, the metadata comparison, the fixture-pointer refusal or the exact-keys rule;
- changing one vendored byte;
- normalising the CRLF vector;
- flipping a verdict in `cases.json`.

Uppercase hex accepted is killed by `feed-reader.test.mjs`. Two mutants are equivalent:
- `allowFixtures: true` in the reader's final validation;
- `requirePublic: false` there.

Any feed that reaches that line already declares itself `real` or `empty` and `public_confirmed`, as the pointer requires. The validator's own consistency rules then refuse a fixture or technical feed, which was checked with both flags lifted. The two flags stay as defence in depth.

## Tests

- `web/tests/feed-reader.test.mjs` (18 tests). Simulated transport (an injected `fetch` over an in-memory site), plus a real HTTP server on `127.0.0.1` with the global `fetch`. It covers the cases above, and also:
  - the application prefix;
  - each of the 20 pointer field rules, with the object never requested;
  - non-200 answers;
  - responses from other origins or other URLs;
  - hostile transports;
  - no residual state between reads;
  - the schema pin;
  - C-05: `issuer` is an actor, not a reason; only `ineligible` maps to `recipient_ineligible`.
- `web/tests/delivery-cases.test.mjs` (3 tests): the 22 producer vectors above, over loopback.
- Browser suite, section `reader`, 7 checks in Chrome over a simulated delivery (Playwright routes; nothing written to disk): official file read and validated with nothing displayed, CRLF, redirect, timeout, fixture, `generated_at` mismatch, other origin. On the built artifact the section checks instead that the reader, the schema and `public/testnet/` are absent (404).

The only feed a production read can accept today is the official public file: empty and `public_confirmed`. The shared non-empty feeds are fixtures, and the tests use them only to show they are refused. The variants marked *synthetic* in the tests are test vectors, not producer output.

## Before activation

1. The producer validates at the source (specification, public projection, digest, delivery check), independently confirms the terminal network responses, and the coordination approves.
2. ~~The producer's delivery check refuses CRLF copies and `generated_at` mismatches.~~ Done in TASK-007 Phase 2 R2 and confirmed on the 22 shared vectors.
3. A coordination decision to display. Then:
   - add the reader and the reviewed schema to the include list;
   - map the delivery directory to `public/testnet/`;
   - configure the source;
   - write the rendering: terminal observations only, coverage ≠ success, and an expected failure ≠ a successful payment.
4. Keep `PUBLIC_DISPLAY = false` until all of that is done.
