"""Artifact registration and SHA-256 verification."""

import hashlib
import unittest

from _support import TempRepo, WASM_BYTES

from mandate_testnet.artifacts import inspect_wasm, register, verify
from mandate_testnet.errors import ArtifactError


class Artifacts(TempRepo):
    def test_register_records_sha256_and_relative_path(self):
        path = self.wasm("gate.wasm")
        reg = register({"mandate_gate": path}, self.root)
        entry = reg["artifacts"]["mandate_gate"]
        self.assertEqual(entry["sha256"], hashlib.sha256(WASM_BYTES).hexdigest())
        self.assertEqual(entry["path"], "build/gate.wasm")
        self.assertEqual(verify(reg, self.root), [])

    def test_missing_artifact(self):
        with self.assertRaisesRegex(ArtifactError, "missing"):
            register({"executor": self.root / "build" / "nope.wasm"}, self.root)

    def test_empty_mapping(self):
        with self.assertRaises(ArtifactError):
            register({}, self.root)

    def test_not_wasm(self):
        path = self.wasm("x.wasm", b"#!/bin/sh\necho hi\n")
        with self.assertRaisesRegex(ArtifactError, "not a WebAssembly"):
            inspect_wasm(path)

    def test_wrong_wasm_version(self):
        path = self.wasm("x.wasm", b"\x00asm\x02\x00\x00\x00")
        with self.assertRaisesRegex(ArtifactError, "version"):
            inspect_wasm(path)

    def test_outside_repo_refused(self):
        outside = self.tmp / "outside.wasm"
        outside.write_bytes(WASM_BYTES)
        with self.assertRaisesRegex(ArtifactError, "inside the repository"):
            register({"gate": outside}, self.root)

    def test_two_roles_same_bytes_refused(self):
        a, b = self.wasm("a.wasm"), self.wasm("b.wasm")
        with self.assertRaisesRegex(ArtifactError, "byte-identical"):
            register({"gate": a, "executor": b}, self.root)

    def test_tamper_and_deletion_detected(self):
        a = self.wasm("a.wasm")
        b = self.wasm("b.wasm", WASM_BYTES + b"\x01")
        reg = register({"gate": a, "executor": b}, self.root)
        a.write_bytes(WASM_BYTES + b"\x02")
        b.unlink()
        problems = "\n".join(verify(reg, self.root))
        self.assertIn("gate: sha256 changed", problems)
        self.assertIn("executor: artifact missing", problems)

    def test_size_warning_is_advisory(self):
        path = self.wasm("big.wasm", WASM_BYTES + b"\x00" * 100)
        info = inspect_wasm(path, max_bytes=64)
        self.assertTrue(info["warnings"])


if __name__ == "__main__":
    unittest.main()
