# TASK-009 — Interactive Demo Experience

Branch: `feat/task-009-demo-experience` · Scope: `web/**`, TASK-009/010/011 docs · Status: approved locally, design frozen (not committed, not published). Testnet evidence: [`TASK-010-evidence-adapter.md`](TASK-010-evidence-adapter.md) and [`TASK-010-delivery-reader.md`](TASK-010-delivery-reader.md), neither active. Distribution: [`TASK-011-web-distribution.md`](TASK-011-web-distribution.md).

## Run locally

```sh
python3 -m http.server 8080 --bind 127.0.0.1 --directory web   # from the repository root
# open http://127.0.0.1:8080        (Portuguese: http://127.0.0.1:8080/?lang=pt)

cd web && npm test                                              # unit/content tests, no dependencies
cd web && npm install && npm run test:browser                   # browser suite (see below)
cd web && npm run dist && npm run serve:dist                    # build and serve the distributable artifact
```

The development servers above expose the whole `web/` directory. The distributable site is only what `npm run dist` copies from the include list ([`TASK-011-web-distribution.md`](TASK-011-web-distribution.md)).

No wallet, backend, credentials, build step or network access is needed to run the page. The page loads nothing from the network; its only external links are three reference anchors.

**Browser suite** (`web/tests/browser/`): `npm install` fetches one pinned dev dependency, `playwright-core@1.57.0`, which downloads no browser. The suite drives a locally installed Chrome (`MANDATE_BROWSER_CHANNEL`, default `chrome`) or any Chromium given in `MANDATE_BROWSER_PATH`. It starts its own static server on `127.0.0.1` (ephemeral port, read-only, `node_modules/` and `tests/` not served) and aborts any request to another origin. `--shots <dir>` also writes screenshots, `--only h1,m2` runs selected sections and `--root <dir>` runs the whole suite on a built site (`npm run test:browser:dist`). It prints the browser, Playwright and Node versions on its first line.

## Experience plan

The goal is that a judge can grasp the problem and try the solution in under 60 seconds. The page reads top to bottom as one argument:

| # | Section | What the judge gets |
|---|---|---|
| — | **Hero** | “Two AI agents. One shared allowance. Revoke only one.” (R2). The lead gives the value for issuers. A two-line cast introduces Nova and Ember as **simulated agents** with their mandates: Nova’s line continues (“its own mandate is active”), Ember’s is cut (“the holder revoked M-02”). One line says what they share. One CTA: **Run interactive demo**, which starts autoplay and brings the running stage on screen. An animated schematic sits beside it. Facts row: 16/16 local tests, 6 signed, no wallet, Testnet *not yet*. |
| 01 | **The problem** | A two-row ledger of what issuer compliance can see. **Spender only**: both requests show the same spender, and “Try to stop Ember” blocks both rows under the illustrative policy “block the shared gateway”. **Spender + mandate**: the holder revokes M-02 and compliance enforces it, so only Ember is blocked. The attempt stays applied when switching views. A note marks the comparison as didactic: the experiment does not implement gateway blocking, and it is not the only capability an issuer has. |
| 02 | **Interactive demo** + **Live decision visualization** | Guided 7-step journey (manual or Autoplay, about 20 s), a control branch, and a free mode. Live metrics, an explicit *Prepared order* ticket, an SVG flow across all 7 actors, and a plain-language decision trace. |
| 03 | **Mandate inspector** | ID, principal, agent, authorized recipient, cap, consumed, remaining, status, sequence and open order, updated live. |
| 04 | **Activity and evidence** | Expandable history with reason, checks and before/after diff; session start-vs-now table; a 850/250 vs 800/200 headline and the revocation-vs-control table, a reference for the two scripted journeys checked against the Rust assertion; the full 16-test report under an expandable element; empty Testnet slot; JSON export. |
| 05 | **Technical overview** | Stellar, Soroban, SEP-57, OpenZeppelin RWA, independent agent authorization and selective revocation, in plain language. Also “What this demo does not claim” and references. |

### Guided journey (implemented exactly as briefed)

| Step | Revocation branch | Control branch |
|---|---|---|
| 1 | Nova transfers 50 → approved | same |
| 2 | Ember transfers 50 → approved | same |
| 3 | Ember **prepares** order O-3 (50 → Atlas, M-02, sequence 1). A ticket appears under *Prepared orders* | same |
| 4 | Holder revokes M-02. The ticket shows “Mandate revoked after this order was prepared”, and a summary next to the guide button reads “O-3 prepared at step 3 · M-02 revoked at step 4” | Holder takes no action |
| 5 | O-3 is presented: path agent → gateway → token, waiting at compliance. All checks are evaluated at step 6 | same |
| 6 | **Issuer compliance rejects** (mandate revoked). Token checks passed; nothing moved | Compliance authorizes; token settles |
| 7 | Nova transfers 50 → approved | same |
| **End** | **Holder 850 · allowance 250 · Nova 100 · Ember 50** | **Holder 800 · allowance 200** |

When the journey ends, the guide panel shows both outcomes side by side (850/250 vs 800/200, O-3 rejected vs accepted) with the current run highlighted.

The full end state also matches all seven values asserted by `signed::presigned_then_revoked_and_matched_control`: holder, recipient, allowance, both spends and both sequences. The page computes both branches live and shows a ✓ against the Rust values.

### Free mode

Choose an agent, amount and recipient (two radio cards: Atlas in the mandate, or Vega verified but outside it). Actions: **Transfer now**, **Prepare order**, **Present** a prepared order, holder **Revoke** per agent, and issuer **Atlas eligibility** toggle. If the guided journey is left at step 5, the in-flight order O-3 is shown with **Let compliance decide**: it is decided exactly once, history is kept, and new transfers wait for that decision. Scenarios you can reproduce: cap exceeded, recipient out of scope, issuer veto (rejected at the token), stale sequence (prepare, transfer directly, then present), replay (a settled order cannot be presented again), invalid amount.

### Visual direction

- Near-black background. Manrope (already in the repo) for type; system monospace for data, IDs and labels. High-contrast display headings.
- Colour carries meaning only: violet = Nova, amber = Ember, green = authorized, red = rejected, yellow = pending. The generic violet-to-amber text gradient was replaced by a solid accent. The two-strand identity now lives in the hero cast: a violet line that continues, and an amber line cut by a red ✕.
- Small text meets 4.5:1 on every surface it is drawn on (`--mute` raised to `#8a85a0`; no opacity-based dimming of text). Touch controls are at least 44 px tall on phones.
- Rules and tables instead of card stacks. Panels appear only where they group controls.
- Existing art reused as **agent portraits**: `nova.jpg` and `ember.jpg` are 14 KB crops of `agents.png`. The 1.68 MB illustration no longer loads, which makes the hero typographic and more institutional. `agents.png` stays in the repo as source art.
- The existing logo `mark.svg` and its palette are kept.

## Architecture

Same stack as before: static HTML, CSS and vanilla JS, now split into ES modules. There is still no build step.

```
web/
  index.html            page structure (all text via data-i18n keys)
  style.css             design tokens, layout, responsive, reduced motion
  js/engine.js          PURE decision model: apply(state, action) → {state, entry}. No DOM, no network.
  js/flow.js            SVG decision diagram (wide + narrow layouts, animation, auto-sized nodes)
  js/i18n.js            complete EN + PT-BR dictionaries, t() with {placeholders}
  js/evidence.js        evidence registry: keeps the three sources separate (facade for the UI)
  js/adapters/          feed-v1.js + schema-lite.js (mandate.testnet.feed/v1 validator), external.js (production boundary:
                        no source configured, PUBLIC_DISPLAY=false), testnet-format.js (legacy manual-slot format check),
                        feed-reader.js (C-01 delivery reader: tested offline, not imported, not distributed)
  data/contracts/       vendored feed v1 schema (byte copy of TASK-007; not distributed)
  js/app.js             UI controller (rendering, events, guided/free modes, export)
  data/local-tests.js   recorded Rust run: 16 tests, EN/PT descriptions, asserted journey vectors
  data/testnet-evidence.js   EMPTY slot for future Testnet records (status: not-deployed)
  tests/*.test.mjs      node:test suites (engine, content/i18n, evidence format, feed v1 adapter, colour contrast)
  tests/fixtures/task-007/  TASK-007 example feeds, for isolated tests only (never imported by the page)
  tests/browser/        reproducible browser suite (run.mjs) and its loopback static server
  tools/                dist-include.txt (the 19 distributed files), dist.mjs, build-dist.mjs, serve-dist.mjs
  dist/                 generated artifact (git-ignored)
  package.json          `npm test`, `npm run test:browser`, `npm run dist`, `npm run serve:dist`,
                        `npm run test:browser:dist`, `npm start` (development); no runtime dependencies
```

**Testnet evidence (TASK-010).** There are three sources, never mixed: `browser-simulation` (each log entry is tagged), `local-rust-test` (recorded) and `stellar-testnet`. External evidence arrives **only** as a `mandate.testnet.feed/v1` document (TASK-007). `js/adapters/feed-v1.js` validates it against the vendored schema and recomputes every derived field. `js/adapters/external.js` decides what may be shown, and in this build that is **nothing**: no feed source is configured, fixture feeds are refused, and `PUBLIC_DISPLAY = false`. The manual slot `data/testnet-evidence.js` stays empty and **cannot** display records. The old `status: 'network-verified'` switch was removed in R2. With no feed, the page shows “Not available”, exactly as before. The authoritative description is [`TASK-010-evidence-adapter.md`](TASK-010-evidence-adapter.md). Each source keeps its own badge (Simulation / Recorded local test / Testnet).

**Removed:** `web/app.js` (replaced by `js/app.js`).

## Preserved functionality

| Before | Now |
|---|---|
| Agent select, amount, recipient, simulate transfer | Free mode (same rules, plus prepare/present) |
| Revoke selected agent | Holder controls: revoke Nova / revoke Ember |
| Recipient “Atlas · eligibility suspended” | Issuer eligibility toggle (same veto, clearer actor) |
| 200 RWA cumulative cap, amount validation 1–1,000 | Same, in the engine and covered by tests |
| 5-step tour + confirm before clearing | 7-step guided journey + control branch; inline confirmation (no blocking `confirm()`) |
| Activity log + Export JSON (`mandate-simulation.json`) | Richer log (reason, checks, before/after); same file name, richer schema |
| Recipient select | Recipient radio cards (same two choices) |
| “How it works” modal | 05 Technical overview section |
| Test report modal + `tests.txt` link | 04 Local test report section (expandable) + same link |
| EN/PT toggle, `?lang=pt` | Same, plus remembered choice and live switch without losing state |

## Validation results

| Suite | Result |
|---|---|
| Rust (`cargo test`, unchanged code) | 16/16 |
| `npm test` | 93/93 (engine, content/i18n, evidence format, contrast, feed v1 adapter, delivery reader, the 22 shared delivery vectors, distribution) |
| `npm run test:browser` (source tree) | every check passes; includes the 36 geometric journeys (9 sizes × EN/PT × motion on/off) and the four financial journeys (850/150/250 revocation, 800/200/200 control) |
| `npm run test:browser:dist` (built artifact, plain static host) | the same suite passes on the 19 distributed files |

The versioned browser suite in `web/tests/browser/` replaced an external script that the initial delivery used.

## Honesty guardrails in the UI

- A top bar states local browser simulation, no wallet, network or real assets, and that agents are scripted, not live AI. It scrolls away; a short **Simulation** seal stays in the sticky header on every screen size, and badges mark each evidence source.
- Prepared orders are labelled “Simulated authorization”, with a note that no key or signature exists in the page.
- Identifiers are labels (M-01, O-3), never addresses or hashes. A test asserts there are no 64-hex or `G…` strings.
- Testnet: “Not available”, with an empty slot. Not a regulatory certification. Candidate architecture names are not shown; the overview says the final architecture is under evaluation.

## Limitations

- The browser model is didactic. Its check order (token, then compliance) is for explanation, and the page says so next to the trace. In the Rust fixture any failure rolls back the whole invocation, and the tests assert rejection and state, not a specific error code. The browser assumes valid authorization and forwarding and does not model nonces, authorization, mandate or allowance expiry, joint issuance, signer replacement or host rollback. Expiry is covered by the Rust tests.
- Some rules belong to the interface, not the contracts: the 1–1,000 input range, one open order per agent, and rejected orders closing for good. The page lists this under “What this demo does not claim”.
- The Rust comparison uses values transcribed from `src/signed.rs` and `tests.txt` into `data/local-tests.js`. The page does not run Rust.
- Mixed touch and keyboard use on phones: in the single-column layout the dock becomes inert once the visitor scrolls away from the demo, so keyboard focus that was on its Pause falls to the page body, and the next Tab can land far from the visible section (in a review run, on the footer's back-to-top link). Navigation is not blocked and nothing jumps. A fix needs testing on real devices and screen readers. It is documented, not redesigned.
- The browser suite runs on Chrome/Chromium only. Safari, Firefox and WebKit were not tested, and neither were physical devices or a screen reader. The layout uses standard CSS; `:has()` is used for one cosmetic invalid-state border and degrades gracefully.
- The repository root `README.md` (out of scope) still describes the older simulator flow. The command it gives still works; its walkthrough text could be refreshed in a later task.
- `web/package.json` has no runtime dependencies. Its single dev dependency, `playwright-core`, is used only by the browser suite; `web/.gitignore` excludes `node_modules/`.
