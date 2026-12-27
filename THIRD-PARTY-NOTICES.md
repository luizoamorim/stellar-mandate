# Third-party components

These notices describe dependencies and assets used by Mandate. They do not grant a license to Mandate itself. See [License](README.md#license).

## Contract packages

The table lists the external Rust packages in the normal dependency trees of the four contracts for the `wasm32v1-none` target, excluding procedural macros. Versions come from `Cargo.lock`. To reproduce the list:

```sh
cargo tree --offline --locked -p <contract> -e normal,no-proc-macro --target wasm32v1-none --prefix none
```

Here `<contract>` is `mandate-gate`, `executor`, `rwa-token` or `demo-identity`. The inventory is conservative: a package in the table does not mean that the optimized binary contains its code. Where a package offers a choice of licenses, the linked text is one permissive option. Preserve the applicable notices when you redistribute the corresponding binaries.

| Package | Version | Declared license | Notice |
|---|---|---|---|
| [byteorder](https://crates.io/crates/byteorder/1.5.1) | 1.5.1 | Unlicense OR MIT | [Text](third-party/byteorder-1.5.1.txt) |
| [data-encoding](https://crates.io/crates/data-encoding/2.11.1) | 2.11.1 | MIT | [Text](third-party/data-encoding-2.11.1.txt) |
| [escape-bytes](https://crates.io/crates/escape-bytes/0.1.1) | 0.1.1 | Apache-2.0 | [Text](third-party/escape-bytes-0.1.1.txt) |
| [ethnum](https://crates.io/crates/ethnum/1.5.3) | 1.5.3 | MIT OR Apache-2.0 | [Text](third-party/ethnum-1.5.3.txt) |
| [hash32](https://crates.io/crates/hash32/0.3.1) | 0.3.1 | MIT OR Apache-2.0 | [Text](third-party/hash32-0.3.1.txt) |
| [heapless](https://crates.io/crates/heapless/0.8.0) | 0.8.0 | MIT OR Apache-2.0 | [Text](third-party/heapless-0.8.0.txt) |
| [num-traits](https://crates.io/crates/num-traits/0.2.19) | 0.2.19 | MIT OR Apache-2.0 | [Text](third-party/num-traits-0.2.19.txt) |
| [soroban-env-common](https://github.com/stellar/rs-soroban-env/blob/5061e9c40ce6fc74ade9b9b3b49465b0cf7fdccb/LICENSE) | 28.0.2 | Apache-2.0 | [Text](third-party/soroban-env-28.0.2.txt) |
| [soroban-env-guest](https://github.com/stellar/rs-soroban-env/blob/5061e9c40ce6fc74ade9b9b3b49465b0cf7fdccb/LICENSE) | 28.0.2 | Apache-2.0 | [Text](third-party/soroban-env-28.0.2.txt) |
| [soroban-sdk](https://github.com/stellar/rs-soroban-sdk/blob/48d506712f964094d14176e2f0b02afcd1054567/LICENSE) | 28.0.0 | Apache-2.0 | [Text](third-party/soroban-sdk-28.0.0.txt) |
| [stable_deref_trait](https://crates.io/crates/stable_deref_trait/1.2.1) | 1.2.1 | MIT OR Apache-2.0 | [Text](third-party/stable_deref_trait-1.2.1.txt) |
| [static_assertions](https://crates.io/crates/static_assertions/1.1.0) | 1.1.0 | MIT OR Apache-2.0 | [Text](third-party/static_assertions-1.1.0.txt) |
| [stellar-contract-utils](https://github.com/OpenZeppelin/stellar-contracts/blob/ddc327eb92d63709436da3a8455f641c2d5476c5/LICENSE) | 0.8.0 | MIT | [Text](third-party/openZeppelin-stellar-0.8.0.txt) |
| [stellar-governance](https://github.com/OpenZeppelin/stellar-contracts/blob/ddc327eb92d63709436da3a8455f641c2d5476c5/LICENSE) | 0.8.0 | MIT | [Text](third-party/openZeppelin-stellar-0.8.0.txt) |
| [stellar-strkey](https://crates.io/crates/stellar-strkey/0.0.16) | 0.0.16 | Apache-2.0 | [Text](third-party/stellar-strkey-0.0.16.txt) |
| [stellar-tokens](https://github.com/OpenZeppelin/stellar-contracts/blob/ddc327eb92d63709436da3a8455f641c2d5476c5/LICENSE) | 0.8.0 | MIT | [Text](third-party/openZeppelin-stellar-0.8.0.txt) |
| [stellar-xdr](https://crates.io/crates/stellar-xdr/28.0.0) | 28.0.0 | Apache-2.0 | [Text](third-party/stellar-xdr-28.0.0.txt) |

The lockfiles also contain build, host, platform and test dependencies that are not part of the contract binaries. The test harness, for example, uses `ed25519-dalek` (BSD-3-Clause), `rand_core` and `sha2` (MIT OR Apache-2.0). Their own license terms apply.

## Browser demo and developer tools

- **Font.** Manrope by The Manrope Project Authors, under the [SIL Open Font License 1.1](web/OFL.txt), which ships with the font. The bundled license file records copyright 2018, and the font metadata records copyright 2019.
- **Images.** Nova and Ember are scripted demo agents. Their portraits are crops of the source illustration `web/agents.png`, which carries AI-generation provenance metadata. The project mark is `web/mark.svg`.
- **JavaScript.** The static site loads no third-party JavaScript packages. [playwright-core](https://github.com/microsoft/playwright/blob/v1.57.0/LICENSE) 1.57.0 (Apache-2.0) is a development dependency of the browser test suite. It is not part of the site.
- **Python.** The offline Testnet tooling uses only the Python standard library.
- **Toolchains.** Rust, Cargo, Stellar CLI, Node.js, Python, browsers and shell utilities are external tools under their own licenses. They are not distributed with this repository.
