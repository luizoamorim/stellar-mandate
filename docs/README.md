# Documentation

Start with the [project README](../README.md). This directory holds the public guides, the interface specifications and the engineering record of each development task.

## Guides (English)

| Document | Purpose |
|---|---|
| [REPRODUCE.md](REPRODUCE.md) | Run the demo, the browser and infrastructure tests, the package checks and the contract builds |
| [TESTNET-EVIDENCE.md](TESTNET-EVIDENCE.md) | The register for network evidence. Confirmed receipts are in [TESTNET-RECEIPTS.md](TESTNET-RECEIPTS.md). |
| [TASK-009-demo-experience.md](TASK-009-demo-experience.md) | The browser demo: journeys, controls, limitations and test suites |
| [TASK-010-delivery-reader.md](TASK-010-delivery-reader.md), [TASK-010-evidence-adapter.md](TASK-010-evidence-adapter.md) | The inactive feed reader and evidence adapter, tested offline |
| [TASK-011-web-distribution.md](TASK-011-web-distribution.md) | The reproducible 19-file static distribution of the site |

## Specifications and engineering reports (mostly Portuguese)

| Task | Documents | Subject |
|---|---|---|
| TASK-002 | [DESIGN](TASK-002-DESIGN.md), [ADDENDUM](TASK-002-DESIGN-ADDENDUM.md), [SPIKE-REPORT](TASK-002-SPIKE-REPORT.md), [PHASE2-REPORT](TASK-002-PHASE2-REPORT.md), [REMEDIATION](TASK-002-REMEDIATION.md) | The atomicity design, called A9-H: an Executor attestation checked by the Gate inside the token's hook |
| TASK-004 | [CONTRACT-INTERFACES](TASK-004-CONTRACT-INTERFACES.md), [IMPLEMENTATION](TASK-004-IMPLEMENTATION.md), [REMEDIATION](TASK-004-REMEDIATION.md) | The four independent Wasm contracts and interface package v1 |
| TASK-005 | [CONTRACT-INTERFACES](TASK-005-CONTRACT-INTERFACES.md), [IMPLEMENTATION](TASK-005-IMPLEMENTATION.md), [INDEXER-REQUIREMENTS](TASK-005-INDEXER-REQUIREMENTS-FOR-TASK-007.md), [R1-REMEDIATION](TASK-005-R1-REMEDIATION.md), [R2](TASK-005-R2-COMMIT-CANDIDATE.md), [R3](TASK-005-R3-COMMIT-CANDIDATE.md), [SANITIZATION](TASK-005-R3-SANITIZATION.md) | Gate events, independence of eligibility and delegation, and interface package v2 |
| TASK-007 | [RUNBOOK](TASK-007-RUNBOOK.md), [SCENARIOS](TASK-007-SCENARIOS.md), [EVIDENCE](TASK-007-EVIDENCE.md), [FEED-INTEGRATION](TASK-007-FEED-INTEGRATION.md), [DEPENDENCIES](TASK-007-DEPENDENCIES.md) and [I-04 RECOVERY](TASK-007-I04-RECOVERY.md) (both in English), [TASK-004-INTEGRATION](TASK-007-TASK-004-INTEGRATION.md), phase reports ([1 infrastructure](TASK-007-PHASE-1-INFRASTRUCTURE.md), [1](TASK-007-PHASE-1-REPORT.md), [1 R1](TASK-007-R1-REMEDIATION.md), [2](TASK-007-PHASE-2-REPORT.md), [2 R1](TASK-007-PHASE-2-R1-REPORT.md), [2 R2](TASK-007-PHASE-2-R2-REPORT.md), [2 R3](TASK-007-PHASE-2-R3-REPORT.md)) | The offline Testnet tooling (`mt7`), the deployment plan, evidence formats and open blockers |

## How to read the engineering reports

**They are historical records.** Each report describes the tree at the time it was written. Later reports and the code take precedence where they differ. For example, an early report may describe the older browser simulator or a dependency that was still open at the time.

**Artifact provenance.** The `source.document` field in `infra/testnet/artifacts/task-005/artifact-set.json` retains the original internal review reference from the import. The review is separate from the published package. Use the package manifest and the Wasm checksums to verify the artifacts.

**Some files are pinned by hash.** Several documents and all files under `evidence/`, `reference/` and `spikes/` are checked by the reproduction scripts. They are kept exactly as reviewed, apart from the documented sanitization. Do not edit them to update their wording.

**Role names refer to AI assistants.** The project was developed with AI assistance:

- **Claude A, B and C** are the implementation roles for the contracts, the Testnet tooling and the web demo.
- **Codex A, B and C** are the matching independent review roles.
- **"The coordination"** refers to the human project owner's decisions.

The review reports cited in these documents are internal and not part of the repository. They are AI-assisted reviews, not an external security audit. Where a report cites one, the document summarizes the finding it answers.

**`TASK-004-PLAN` is not in the repository.** It is the internal implementation plan for TASK-004, cited by section number in some source comments and tests. The design it proposed is recorded, with every difference from it, in [TASK-004-CONTRACT-INTERFACES.md](TASK-004-CONTRACT-INTERFACES.md). The test identifiers it introduced, such as AT-01 or AUTH-05, are defined in the test files themselves.

**`$HOME/.config/stellar-mandate/` is a design location, not a personal path.** The Testnet tooling keeps credentials and run state there, outside the repository. No such directory or file is part of this repository.

**Commit proposals are historical.** Some reports contain a suggested commit message. Each suggestion records what was proposed at the time. It is not necessarily the commit that was made.
