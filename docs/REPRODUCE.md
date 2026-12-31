# Reproduce Mandate locally

Use a fresh, disposable Git checkout of the revision under review, and start each section at the repository root. No section needs a wallet, signing seed, network profile, RPC endpoint or funds. Keep the checkout disposable, because the build scripts create outputs and rewrite their own evidence directories.

The sections go from lightest to heaviest. Sections 1 to 3 need no Rust build.

## 1. Run the browser demo

Use Node.js 20 or newer (tested with 24.10.0). Starting the static demo needs no package installation.

```sh
node web/tools/build-dist.mjs && node web/tools/serve-dist.mjs
```

1. Visit <http://127.0.0.1:8090/>.
2. Select **Run interactive demo**, let the seven steps finish and use **Export JSON**.
3. Select **Run the control scenario**. When the first payment finishes, select **Autoplay** or advance the remaining six steps manually. Export again after step 7.
4. Repeat in Portuguese at <http://127.0.0.1:8090/?lang=pt> as a separate run.

The exports should show these values:

| JSON field under `finalState` | Revocation | Control |
|---|---:|---:|
| `holder` | 850 | 800 |
| `received.atlas` | 150 | 200 |
| `allowance` | 250 | 200 |
| `mandates.nova.spent` | 100 | 100 |
| `mandates.ember.spent` | 50 | 100 |
| `mandates.nova.seq` | 2 | 2 |
| `mandates.ember.seq` | 1 | 2 |

The export's `network` field must be `null`, because a browser export cannot show network activity. Stop the server with Ctrl+C. If port 8090 is taken, build first and then run `node web/tools/serve-dist.mjs --port 8091`.

## 2. Test the browser code and the distribution

The unit tests use Node's built-in runner and open loopback ports. The checksum commands need a POSIX shell and `shasum`.

```sh
cd web
node --test 'tests/*.test.mjs'
node tools/build-dist.mjs
(cd dist/site && shasum -a 256 -c ../SHA256SUMS)
shasum -a 256 dist/mandate-site.tar
```

Reference values for the web tree at commit `b723f1f1`, which added the Testnet receipts:

- 103 tests;
- 21 distributed files;
- archive SHA-256 `692194643c18316a60412047b468d108e9224589be9dc96886215cce7ce75408`.

The current web tree has 106 tests. The values above belong to `b723f1f1` and are kept as recorded.

Two builds from the same sources are byte-identical. Only `web/dist/site` is a web root, because the full `web/` directory also holds development files and synthetic data.

The browser suite drives an existing Chrome or Chromium through the development dependency `playwright-core` 1.57.0, which is pinned in `web/package-lock.json`. On a connected machine, install it from `web/` with `npm ci --ignore-scripts --no-audit --no-fund`. The runner never downloads a browser. If the default Chrome channel is unavailable, set `MANDATE_BROWSER_PATH` to a Chromium executable.

```sh
npm run test:browser        # source tree
npm run test:browser:dist   # build, then the same suite on the built site
```

The reference run of the current tree passed 280 of 280 checks on the built site, on Chrome in macOS (arm64). It covers nine viewports, two languages and two motion preferences. On the source tree 285 of 286 pass: one of the reader cases still expects the "Not available" panel shown before the Testnet receipts were added. The built site does not include the inactive feed reader. Its run therefore checks that the reader is absent instead of running the seven reader cases that exist only in the source.

## 3. Verify the contract package and the offline tooling

```sh
(cd dist/mandate-interfaces/v2 && shasum -a 256 -c SHA256SUMS)
scripts/testnet/mt7 artifacts check-set --set-id task-005
scripts/testnet/mt7 schema check
scripts/testnet/mt7 feed validate infra/testnet/public/feed.v1.json --public --digest
```

What to expect:

- The package manifest checks 17 files.
- `check-set` re-verifies the bytes, modules, ABI, constructors, protocol and toolchain metadata of the four v2 artifacts.
- An empty feed is valid. It contains no deployment evidence. It cannot establish whether a deployment exists elsewhere.

The offline CLI needs Bash and Python 3.9 or newer, standard library only.

To run the infrastructure suite on synthetic data, use a disposable Git checkout. These commands give the suite an empty home directory:

```sh
T="$(mktemp -d)"; mkdir "$T/home" "$T/tmp"
RUST_BIN="$(dirname "$(rustup which rustc)")"
env -i HOME="$T/home" TMPDIR="$T/tmp" PATH="$RUST_BIN:/opt/homebrew/bin:/usr/bin:/bin" tests/testnet/run.sh
```

The reference result for commit `d787a5b` is 354 tests passing on Python 3.14.2 and on 3.9.6, with no skips. Commit `5eeecf8`, before the I-04 recovery tests, gave 334. Without the Rust toolchain on `PATH`, one preflight test is skipped and gives its reason. Keep the original bytes of the intentionally malformed delivery vectors: one uses CRLF line endings, others contain invalid JSON and UTF-8.

## 4. Build and test the contracts

**Requirements:**

- Rust and Cargo 1.100.1 with the `wasm32v1-none` target;
- Stellar CLI 28.1.0;
- a POSIX environment with rustup, Bash, Python 3, Git, `patch`, `diff` and `shasum`.

See the [toolchain manifest](../infra/testnet/toolchain.json). The scripts run Cargo offline and need the locked dependencies in the local cache. On a connected machine, fill the cache first with `cargo fetch --locked` for the workspace. Standalone Cargo projects need the same with `--manifest-path`.

**These scripts are heavy.** Each one compiles in a new build root under `target/runs/` and removes it on exit. A full TASK-005 run peaks at about 2 GiB of extra disk space and took about 5 minutes on an Apple Silicon laptop.

```sh
./scripts/build-and-test-task-005.sh         # current tree: two Wasm builds, packages v1 and v2, native and Wasm suites
./scripts/run-task-004-on-reconstructed.sh   # the complete TASK-004 script on the TASK-004 sources rebuilt with patch -R
./scripts/reproduce-task-002.sh              # the frozen TASK-002 native reference: 51 tests and the design spike
```

What the scripts do:

- compile offline, in a new build root on every run;
- run each command on its own and check its exit status;
- hash every test executable they run;
- check exact result counts;
- bind the results to SHA-256 manifests of the sources, executables and tools.

Any failure ends a script with a non-zero status. Require a successful exit and read `evidence/task-005-r1/summary.txt` (or the matching directory) in the disposable checkout. An earlier summary is not a new result. If a prerequisite is missing, fix it and run the script again.

Some files were sanitized for distribution. Local paths, names from outside the project and private review file names were replaced by neutral markers. The pinned manifests are kept as reviewed, and a sanitized file is accepted only with the exact SHA-256 that [`integration-tests/expected/sanitization-r3.map`](../integration-tests/expected/sanitization-r3.map) maps from its pinned original. See [TASK-005-R3-SANITIZATION.md](TASK-005-R3-SANITIZATION.md).

**Lighter, targeted commands.** These use the same toolchain and locked cache. They still compile the test harness.

```sh
stellar contract build --locked
cargo test --locked -p integration-tests --lib                  # ported TASK-002 suite (51)
cargo test --locked -p integration-tests --tests -- ::native    # TASK-004 (27) and TASK-005 (16) scenarios, native
cargo test --locked -p integration-tests --tests -- ::wasm      # the same scenarios on the compiled Wasm
```

To test only the two journeys against the checked-in v2 package, point the harness at the packaged binaries:

```sh
MANDATE_WASM_DIR="$PWD/dist/mandate-interfaces/v2/wasm" cargo test --offline --locked -p integration-tests --test journeys -- journeys_control_and_selective_revocation
```

The [journey test](../integration-tests/tests/journeys.rs) checks the seven values from section 1 and checks that no staged context is left behind.

**Historical material.**

- `web/tests.txt` and `results.txt` hold the 16-test transcript of the original signed experiment at commit `97a9c6a`.
- The current workspace has separate contracts and an integration harness.
- The archived TASK-002 reference has its own lockfile and script.
- Historical manifests refer to the revision they were made for. In particular, the TASK-005 R3 candidate list (`evidence/task-005-r3/candidate.sha256`) passes 389 of 389 entries at commit `245b257`, before the web and documentation changes were combined. Later trees legitimately differ from it.

## 5. Interpret the evidence

The local host runs real Wasm, but it cannot produce a Testnet transaction hash. The [evidence register](TESTNET-EVIDENCE.md) separates local tests, network simulation, off-chain authorization and ledger results. These instructions never deploy anything.

### macOS diagnostic

If a local test build warns that `rust-objcopy` cannot load libLLVM while stripping debug symbols, check the pinned toolchain first. For the focused journey test above, you can prepend `CARGO_PROFILE_DEV_STRIP=none CARGO_PROFILE_TEST_STRIP=none` to the command. This turns off stripping for the local development and test profiles, and the test still reads the same checked-in Wasm. Do not use this workaround to certify a new release build.
