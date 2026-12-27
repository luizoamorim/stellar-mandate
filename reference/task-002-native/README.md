# TASK-002 native reference (frozen before the Wasm extraction)

This directory freezes the reviewed and remediated TASK-002 Phase 2 A9-H implementation before the TASK-004 Wasm extraction. It is a standalone crate (`mandate-spike`) with its own `Cargo.lock`. That lock is byte-identical to the Phase 2 lock (`9a069aeb…2815`). The root workspace excludes this directory.

- `src/gate.rs` and `src/executor.rs` hold the definitive A9-H logic as reviewed by the independent reviewer in Phase 2, plus the F2-02 remediation (`issuer != Gate`).
- `src/tests.rs` and `src/signed.rs` hold the 16 TASK-001 scenarios, ported.
- `src/phase2/` holds the Phase 2 evidence suite and the F2-01/F2-04 remediation.
- `MANIFEST.sha256` lists the SHA-256 of every file here, except the manifest itself.

The TASK-004 contracts in `contracts/` were extracted from this code. The TASK-002 suite also runs against the extracted contracts in `integration-tests/` (see `docs/TASK-004-IMPLEMENTATION.md`).

Reproduce from the repository root:

    ./scripts/reproduce-task-002.sh

The reviewed Phase 2 version (before remediation) can be rebuilt with `patch -R` from `evidence/task-002-remediation/remediation.diff`. Check it against `evidence/task-002-remediation/reviewed-tree.sha256`.
