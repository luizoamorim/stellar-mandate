# Security policy

Mandate is an experimental prototype. It has not been audited. It runs only on Stellar Testnet, as listed in [the receipts](docs/TESTNET-RECEIPTS.md), and is not deployed on Mainnet. Use only synthetic data and disposable local environments, and never entrust it with real funds or identity documents. The historical prototypes and evidence snapshots in this repository are kept for comparison. They are not maintained releases.

## Reporting a vulnerability

Report privately. On the repository's **Security** tab, use **Report a vulnerability**. If that option is not available, open a public issue that only asks for a private contact channel. Do not describe the problem in it, and wait for the private channel before sending details.

Include:

- the affected commit and component;
- the invariant you expected and the behavior you observed;
- a minimal local example with invented data;
- the level where you observed it: browser simulation, native tests, Wasm tests or a network.

Leave out keys, seed phrases, wallet files, access tokens, unredacted logs and personal information.

Please coordinate disclosure with the maintainers. Do not interact with third-party accounts, production networks or live assets to demonstrate a problem.

## Trust boundaries

- **The Executor's code and wiring are trusted.** The Gate relies on the configured Executor for the origin of the staged context.
- **Eligibility and revocation are separate controls.** Neither one replaces the other.
- **A revocation rejection proves nothing about the signature.** The Gate rejects a revoked mandate before it checks the agent's authorization.
- **The browser holds no keys and signs nothing.** Its exports are user-controlled data.
- **A feed digest binds a file to its pointer.** On its own it cannot show that a transaction was included in the ledger.
- **The default web distribution keeps public evidence display disabled.**
