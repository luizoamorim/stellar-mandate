# Contributing to Mandate

Thank you for your interest. Start with the [two payment outcomes](README.md#how-to-run) and the [reproduction guide](docs/REPRODUCE.md). Report security issues privately, as described in the [security policy](SECURITY.md).

## Current status of contributions

The original code and documentation are licensed under the [Apache License, Version 2.0](LICENSE). See the [license section](README.md#license) for the scope of the license and the separate treatment of visual assets.

For now, please limit contributions to issues and feedback. Pull requests are not yet open.

## Opening an issue

Describe the behavior you expected and the behavior you observed. Include a minimal reproducible example and the component involved. State which level you observed it on, because results from one level say nothing about the others:

- the browser simulation (`web/`);
- the local Soroban host, native or Wasm (`integration-tests/`);
- the offline Testnet tooling (`scripts/testnet/`);
- a Stellar network.

Discuss any change to the authorization tuple, the event format or an evidence schema in an issue before you implement it.

## Future pull requests

Once contributions open:

- keep each change focused;
- name its base commit;
- include the exact commands you ran and their results;
- explain any checks you skipped;
- list the sources and rights for new third-party code or artwork;
- identify generated or AI-assisted material and describe how you checked it.

## Review expectations

- **Contracts.** Test acceptance and rejection on both the native and the Wasm paths. Compare balances, allowance, spending and sequences. Check that a rejection restores the prior state, including any context already present.
- **Evidence.** Keep local, synthetic and confirmed network records separate. Preserve the original bytes of the intentionally malformed delivery fixtures. When a schema changes, update the producer and consumer tests together.
- **Browser.** Test both scenarios in English and Portuguese, including keyboard navigation, compact screens and reduced motion. Check the built site as well as the source.
- **Documentation.** Run every instruction from a clean copy. Keep each historical manifest attached to the revision it describes.

Do not update historical evidence just to make a check pass. Keep private keys, seed phrases, personal account details, local paths, raw network responses and private reviews out of issues, examples and commits.
