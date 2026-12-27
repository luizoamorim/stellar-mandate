# Mandate interface packages

Versioned, clean interface packages for the four Mandate contracts. Every package is generated from verified Wasm bytes by the build scripts and is checked byte for byte on every run. Nothing here has been deployed or validated on a network.

| Version | Task | Status | Use |
| --- | --- | --- | --- |
| [`v1/`](v1/README.md) | TASK-004 | Reviewed (independent review, PASS_WITH_CONDITIONS), remediated W-01 to W-05 | Historical. No Gate events. |
| [`v2/`](v2/README.md) | TASK-005 | Local only, pending independent review | Current. The Gate emits `mandate_issued`, `mandate_revoked` and `mandate_executed`. |

From v1 to v2:
- **Gate:** only the Gate artifact changes (`mandate_gate.wasm`, 13 712 → 15 174 bytes).
- **Unchanged:** `executor.wasm`, `rwa_token.wasm` and `demo_identity.wasm` are byte-identical in both versions.
- **ABI:** the only difference is the three event entries in `abi/mandate_gate.abi`. Functions, types and errors are unchanged.

## Layout of each version

| Path | Content |
| --- | --- |
| `wasm/*.wasm` | The exact bytes tested (native/Wasm parity, generated clients, ABI). |
| `spec/*.json` | `stellar contract info interface --output json-formatted`. Data only: stdout is kept separate from the CLI log, and the JSON is parsed by the build. |
| `spec/*.rs` | `stellar contract info interface --output rust`: generated clients and types. The suite compiles them and uses them against these Wasm (`integration-tests/tests/generated_clients.rs`). |
| `abi/*.abi` | Canonical ABI: every function, struct, union, error code and event, one line each, sorted. `integration-tests/tests/abi.rs` compares it with the Wasm. |
| `manifest.json` | Hashes, sizes, functions, errors, events, constructors, salts, deployment order, toolchain and contract sources (SHA-256). |
| `SHA256SUMS` | SHA-256 of every file above. The README is not included. |

Check a package:

    cd dist/mandate-interfaces/v2 && shasum -a 256 -c SHA256SUMS

Regenerate and verify a package. The TASK-004 script applies to the TASK-004 sources only; see `docs/TASK-004-REMEDIATION.md`.

    ./scripts/build-and-test-task-005.sh
