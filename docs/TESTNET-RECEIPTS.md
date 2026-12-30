# Stellar Testnet receipts

Testnet only (`Test SDF Network ; September 2015`), no real assets. Source commit `100e0336304fc1ee1431415609e0c0b16aef6bb2`. Confirmed by an internal reviewer (Codex-A), not an external audit, at 2026-12-29T04:15:11Z.
[How to reproduce](https://github.com/luizoamorim/stellar-mandate/blob/main/docs/TESTNET-REPRODUCTION.md).

| Scenario | Contract | Contract ID | Creation transaction | Ledger |
|---|---|---|---|---|
| revocation | demo_identity | [`CBPSGFSYFFXCIMVTNMWVZ4P2RBGWB7YH5V4HGJGIQL7FVHL2E77FJB3J`](https://stellar.expert/explorer/testnet/contract/CBPSGFSYFFXCIMVTNMWVZ4P2RBGWB7YH5V4HGJGIQL7FVHL2E77FJB3J) | [`a09072ffb2f6bce1c4333505249bdddfeb376efd48e7a164199afa6155e1cd01`](https://stellar.expert/explorer/testnet/tx/a09072ffb2f6bce1c4333505249bdddfeb376efd48e7a164199afa6155e1cd01) | 6498592 |
| revocation | mandate_gate | [`CB2ZKY4F7AGXMVKDH6SIXIK6MQHASN6MWML3WHHE37PPFTCHA2QVX665`](https://stellar.expert/explorer/testnet/contract/CB2ZKY4F7AGXMVKDH6SIXIK6MQHASN6MWML3WHHE37PPFTCHA2QVX665) | [`d43d315c6b233a07fe1bcde436506024700b046ad8f277f5780961dded229ac4`](https://stellar.expert/explorer/testnet/tx/d43d315c6b233a07fe1bcde436506024700b046ad8f277f5780961dded229ac4) | 6498594 |
| revocation | executor | [`CBNG6PFAJCZU7UQOC2FXIND4B5ARA2EGA637DRRR3OXLMBIGOSOHARB7`](https://stellar.expert/explorer/testnet/contract/CBNG6PFAJCZU7UQOC2FXIND4B5ARA2EGA637DRRR3OXLMBIGOSOHARB7) | [`87deef1c21fbf961eeeb48396cc1f07274533110cccdd81b83b30b162791d569`](https://stellar.expert/explorer/testnet/tx/87deef1c21fbf961eeeb48396cc1f07274533110cccdd81b83b30b162791d569) | 6498596 |
| revocation | rwa_token | [`CDDDVWKNGSVTCU7EAJ5OMFJOGKIEBVH6UDVFIF7PBJXBGL75VHIZFEJA`](https://stellar.expert/explorer/testnet/contract/CDDDVWKNGSVTCU7EAJ5OMFJOGKIEBVH6UDVFIF7PBJXBGL75VHIZFEJA) | [`5ae1d97495a719fc5e2153b650773f3ff0dbcbe87d31bfe9a02b3456b4dda097`](https://stellar.expert/explorer/testnet/tx/5ae1d97495a719fc5e2153b650773f3ff0dbcbe87d31bfe9a02b3456b4dda097) | 6498598 |

| Uploaded code | Wasm SHA-256 | Transaction | Ledger |
|---|---|---|---|
| demo_identity | `16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917` | [`ea3bde18b5975ab5cda5960c178853c0a0f905599c06debb89aced12cd9d7ec6`](https://stellar.expert/explorer/testnet/tx/ea3bde18b5975ab5cda5960c178853c0a0f905599c06debb89aced12cd9d7ec6) | 6498460 |
| mandate_gate | `f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84` | [`c69c6428a2d6de9cb39b4b8db1ee2ab819515a409957ec79b9d8e5280c94bde6`](https://stellar.expert/explorer/testnet/tx/c69c6428a2d6de9cb39b4b8db1ee2ab819515a409957ec79b9d8e5280c94bde6) | 6498587 |
| executor | `ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f` | [`186ccac591f559866306228822e820a096a295e31681918e6970fb3bb9da2017`](https://stellar.expert/explorer/testnet/tx/186ccac591f559866306228822e820a096a295e31681918e6970fb3bb9da2017) | 6498589 |
| rwa_token | `60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3` | [`a6e8a8a221459047f3d8895cc6e0cd073663c16c4036d7c4556b886522aa5d13`](https://stellar.expert/explorer/testnet/tx/a6e8a8a221459047f3d8895cc6e0cd073663c16c4036d7c4556b886522aa5d13) | 6498591 |

| Step | Result | Transaction | Ledger | Error | Events |
|---|---|---|---|---|---|
| C0.1 | success | [`b641f5542cfb467cd827b4514610cb516acf7a8bf73e610ec67d561674df3661`](https://stellar.expert/explorer/testnet/tx/b641f5542cfb467cd827b4514610cb516acf7a8bf73e610ec67d561674df3661) | 6498600 | - | - |
| C0.2 | success | [`e1b53d81f9b9475b4b7540e5def56cfb00630c38f11ed1b2107c8c2ee72cae64`](https://stellar.expert/explorer/testnet/tx/e1b53d81f9b9475b4b7540e5def56cfb00630c38f11ed1b2107c8c2ee72cae64) | 6498602 | - | - |
| C0.3 | success | [`578710d0399647bb3d2a45db2fb9221407ba0e86d62c1f080cae9036097c99a0`](https://stellar.expert/explorer/testnet/tx/578710d0399647bb3d2a45db2fb9221407ba0e86d62c1f080cae9036097c99a0) | 6498604 | - | - |
| C0.4 | success | [`82302e0730b1f1e10e9425e522797068da1c83143480caae602ea40bc147c881`](https://stellar.expert/explorer/testnet/tx/82302e0730b1f1e10e9425e522797068da1c83143480caae602ea40bc147c881) | 6498606 | - | mint |
| C0.5 | success | [`c3649fbdbf0928049706423dc7abed3bfe4576d9eede1dd638b82dc4cbb9f0b8`](https://stellar.expert/explorer/testnet/tx/c3649fbdbf0928049706423dc7abed3bfe4576d9eede1dd638b82dc4cbb9f0b8) | 6498608 | - | approve |
| C0.6 | success | [`039c8eaae1a9ed5aad4566198145c36e3194be1af1a54574b7c4d1c00e7ae8b1`](https://stellar.expert/explorer/testnet/tx/039c8eaae1a9ed5aad4566198145c36e3194be1af1a54574b7c4d1c00e7ae8b1) | 6498610 | - | mandate_issued |
| C0.7 | success | [`d5b28a39c05e1a521a0dfee4c469eddae9ecbd062310cb6e758418dc62568ae8`](https://stellar.expert/explorer/testnet/tx/d5b28a39c05e1a521a0dfee4c469eddae9ecbd062310cb6e758418dc62568ae8) | 6498612 | - | mandate_issued |
| C1 | success | [`08fdf51e06a3f4bcf5706c96adb6de7c6056d6055e3f649b907168a60d11dc7c`](https://stellar.expert/explorer/testnet/tx/08fdf51e06a3f4bcf5706c96adb6de7c6056d6055e3f649b907168a60d11dc7c) | 6498614 | - | mandate_executed, transfer |
| C2 | success | [`fe232b8bddb340072709002a6a5f1e5fb8af6c28664e356d3e7b6f7754e63027`](https://stellar.expert/explorer/testnet/tx/fe232b8bddb340072709002a6a5f1e5fb8af6c28664e356d3e7b6f7754e63027) | 6498616 | - | mandate_executed, transfer |
| C4 | success | [`77088cc922878669c32a077d4ddf18e684ce0d92d49cb2a3c9a18644cf833eb0`](https://stellar.expert/explorer/testnet/tx/77088cc922878669c32a077d4ddf18e684ce0d92d49cb2a3c9a18644cf833eb0) | 6498619 | - | mandate_revoked |
| C6 | success | [`46227bd5dda29c1d769762975d6983a6b3ab5aa9f7cd2aededc83b050598be93`](https://stellar.expert/explorer/testnet/tx/46227bd5dda29c1d769762975d6983a6b3ab5aa9f7cd2aededc83b050598be93) | 6498621 | - | mandate_executed, transfer |
| C5 | simulation_refused | not in a ledger | - | 10 | - |

| After step | holder | atlas | allowance | novaSpent | novaSeq | emberSpent | emberSeq |
|---|---|---|---|---|---|---|---|
| C1 | 950 | 50 | 350 | 50 | 1 | 0 | 0 |
| C2 | 900 | 100 | 300 | 50 | 1 | 50 | 1 |
| C4 | 900 | 100 | 300 | 50 | 1 | 50 | 1 |
| C6 | 850 | 150 | 250 | 100 | 2 | 50 | 1 |

`simulation_refused`: according to the demo run record, the order was simulated against the live Testnet state and refused (the error code is the one the run recorded). It was never submitted, so it has no transaction hash, ledger, fee or explorer link, and it is not counted as a transaction.

Earlier Ember order: the run records an authorization check while M-02 was still active; it was not independently confirmed by the reviewer, so the refusal alone does not show that the order was validly signed.

The control scenario was not run on Testnet. It exists only as the local browser simulation and the local Rust tests.
