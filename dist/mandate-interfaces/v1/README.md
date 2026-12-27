# Mandate interfaces v1 (TASK-004)

**Historical.** These are the four Wasm artifacts reviewed by the independent reviewer in the TASK-004 review (PASS_WITH_CONDITIONS), byte for byte. After the remediation (W-01 to W-05), clean specifications, verified clients and a canonical ABI accompany them. This version has no Gate events. Use [`../v2`](../v2/README.md) for new integration.

| Artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `mandate_gate.wasm` | 13 712 | `fb237fa9a96dd1567840585e52a6365450e2ad54d13b8480829b71212ea8ed7d` |
| `executor.wasm` | 3 473 | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` |
| `rwa_token.wasm` | 12 218 | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` |
| `demo_identity.wasm` | 2 202 | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` |

What `scripts/build-and-test-task-004.sh` produced and checked, on the TASK-004 sources:
- **Build:** two builds in new targets, compared with each other and with `evidence/task-004/wasm`.
- **Specs:** stdout and stderr kept separate, and the JSON parsed.
- **Clients:** the generated Rust clients compiled and exercised.
- **ABI:** compared with `integration-tests/abi/v1`.

The TASK-005 script now rebuilds these bytes from the TASK-004 sources, which it reconstructs with `patch -R`.

The interfaces are described in `docs/TASK-004-CONTRACT-INTERFACES.md`, with the W-05 corrections. Not validated on any network.
