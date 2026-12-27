"""Preflight with a fake probe: tool versions, lockfile, isolation and the five
separate readiness levels (R1, P0-01)."""

import json
import shutil
import unittest
from pathlib import Path

from _support import FAKE_SEED_SHAPE, INFRA, WASM_BYTES, TempRepo

from mandate_testnet.preflight import LEVELS, Preflight, Probe

LOCK_OK = """
[[package]]
name = "soroban-sdk"
version = "28.0.0"

[[package]]
name = "soroban-env-host"
version = "28.0.2"

[[package]]
name = "stellar-tokens"
version = "0.8.0"
"""
ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token")


def metadata(packages):
    return (0, json.dumps({"packages": [{"name": n, "targets": [{"name": n, "crate_types": types}]} for n, types in packages]}), "")


class FakeProbe(Probe):
    def __init__(self, root: Path, environ=None, **over):
        super().__init__(environ if environ is not None else {"HOME": "/nonexistent-home", "PATH": "/usr/bin"})
        self.root = root
        self.answers = {
            "rustc --version": (0, "rustc 1.100.1 (20ddd0171 2026-11-25)\n", ""),
            "cargo --version": (0, "cargo 1.100.1 (3acc79c0c 2026-11-05)\n", ""),
            "rustc --print sysroot": (0, "/fake/sysroot\n", ""),
            "stellar --version": (0, "stellar 28.1.0 (c0f4)\nstellar-xdr 28.0.0 (d0f1)\n", ""),
            "git rev-parse HEAD": (0, "0123456789abcdef0123456789abcdef01234567\n", ""),
            "git rev-parse --abbrev-ref HEAD": (0, "feat/x\n", ""),
            "git status --porcelain": (0, "", ""),
            "cargo metadata": metadata([("mandate-spike", ["lib"])]),
        }
        self.answers.update(over)
        self.files = {"/fake/sysroot/lib/rustlib/wasm32v1-none"}

    def run(self, argv, cwd=None):
        key = " ".join(argv)
        for prefix, answer in self.answers.items():
            if key == prefix or key.startswith(prefix + " "):
                return answer
        return 127, "", "not found"

    def exists(self, path):
        return str(path) in self.files or Path(path).exists()

    def python_version(self):
        return (3, 12, 0)


class PreflightCase(TempRepo):
    def setUp(self):
        super().setUp()
        (self.root / "Cargo.lock").write_text(LOCK_OK)
        for name in ("toolchain.json", "deploy-plan.json"):
            shutil.copy(INFRA / name, self.root / "infra" / "testnet" / name)

    def run_preflight(self, probe=None, **kw):
        probe = probe or FakeProbe(self.root)
        kw.setdefault("private_dir", self.private)
        return Preflight(self.root, probe=probe, **kw).run()

    def by_id(self, report, cid):
        return [c for c in report["checks"] if c["id"] == cid]

    def ready(self, report):
        return {k: v["ready"] for k, v in report["readiness"].items()}

    def plan(self):
        return json.loads((self.root / "infra/testnet/deploy-plan.json").read_text())

    def write_plan(self, plan):
        (self.root / "infra/testnet/deploy-plan.json").write_text(json.dumps(plan))

    def declare_artifacts(self, data_for=None, packages=True, update_expected=False):
        """Copy the real artifact set into the temp repo; optionally overwrite
        role files with other bytes (to exercise the refusals)."""
        import hashlib

        dest = self.root / "infra" / "testnet" / "artifacts"
        if not dest.exists():
            shutil.copytree(INFRA / "artifacts", dest)
        plan = self.plan()
        for role in ROLES:
            c = plan["contracts"][role]
            c["package"] = role.replace("_", "-") if packages else None
            c["blocked_by"] = []
            path = self.root / c["artifact"]
            if data_for is not None:
                path.write_bytes(data_for(role))
            if update_expected:
                data = path.read_bytes()
                c["expected"] = {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}
        self.write_plan(plan)
        return plan

    def real(self, role):
        set_id = json.loads((INFRA / "deploy-plan.json").read_text())["artifact_set"]
        return (INFRA / "artifacts" / set_id / f"{role}.wasm").read_bytes()


class Levels(PreflightCase):
    def test_reference_environment_is_infra_ready_only(self):
        report = self.run_preflight()
        self.assertEqual(self.ready(report), {"infrastructure_prepared": True, "contracts_built": False,
                                              "configuration_validated": False, "deployment_authorized": False,
                                              "deployment_confirmed": False, "demonstration_ready": False})
        self.assertEqual(self.by_id(report, "artifacts.crates")[0]["status"], "blocked")
        self.assertNotIn("deployment_ready", report, "the ambiguous indicator was removed")
        self.assertEqual(list(report["readiness"]), list(LEVELS))

    def test_reviewer_repro_generic_cdylib_and_empty_files_is_not_ready(self):
        """Codex B P0-01: one generic cdylib + four empty files gave deployment_ready=true."""
        probe = FakeProbe(self.root, **{"cargo metadata": metadata([("demo", ["cdylib"])])})
        self.declare_artifacts(data_for=lambda role: b"", packages=False)
        report = self.run_preflight(probe)
        ready = self.ready(report)
        self.assertTrue(ready["infrastructure_prepared"])
        self.assertFalse(ready["contracts_built"])
        self.assertFalse(ready["deployment_authorized"])
        self.assertEqual(self.by_id(report, "artifacts.crates")[0]["status"], "blocked")
        self.assertIn("empty or truncated", self.by_id(report, "artifacts.files")[0]["detail"])

    def test_invalid_identical_or_shared_artifacts_fail(self):
        probe = FakeProbe(self.root, **{"cargo metadata": metadata([(r.replace("_", "-"), ["cdylib", "rlib"]) for r in ROLES])})
        self.declare_artifacts(data_for=lambda role: b"\x7fELF" + b"\x00" * 100)
        self.assertIn("not a WebAssembly", self.by_id(self.run_preflight(probe), "artifacts.files")[0]["detail"])
        self.declare_artifacts(data_for=lambda role: self.real("executor"))
        self.assertIn("byte-identical", self.by_id(self.run_preflight(probe), "artifacts.files")[0]["detail"])

    def test_reviewer_repro_malformed_module_with_valid_header(self):
        """Codex B R1 §4.2: 78 bytes, v1 header, invalid body -> was contracts_built=yes."""
        bad = b"\x00asm\x01\x00\x00\x00" + bytes([0x2a]) + b"\x00" * 69
        self.declare_artifacts(data_for=lambda role: bad if role == "executor" else self.real(role), update_expected=True)
        report = self.run_preflight()
        self.assertFalse(self.ready(report)["contracts_built"])
        self.assertIn("executor: malformed WASM", self.by_id(report, "artifacts.files")[0]["detail"])

    def test_reviewer_repro_swapped_roles(self):
        """Codex B R1 §4.2: Executor and Token paths swapped -> was contracts_built=yes."""
        self.declare_artifacts()
        plan = self.plan()
        c = plan["contracts"]
        c["executor"]["artifact"], c["rwa_token"]["artifact"] = c["rwa_token"]["artifact"], c["executor"]["artifact"]
        self.write_plan(plan)
        detail = self.by_id(self.run_preflight(), "artifacts.files")[0]["detail"]
        self.assertIn("executor: sha256 differs", detail)
        self.assertIn("executor: ABI differs", detail)

    def test_abi_type_change_is_detected(self):
        """Codex B R1 §6.1: gate Address -> u32 still gave [gate] by name."""
        self.declare_artifacts()
        ref = self.root / "infra/testnet/artifacts" / self.plan()["artifact_set"] / "abi/executor.json"
        abi = json.loads(ref.read_text())
        abi["functions"]["__constructor"]["inputs"] = [["gate", "u32"]]
        ref.write_text(json.dumps(abi))
        detail = self.by_id(self.run_preflight(), "artifacts.files")[0]["detail"]
        self.assertIn("functions.__constructor", detail)

    def test_package_without_cdylib_fails(self):
        probe = FakeProbe(self.root, **{"cargo metadata": metadata([(r.replace("_", "-"), ["lib"]) for r in ROLES])})
        self.declare_artifacts()
        report = self.run_preflight(probe)
        self.assertEqual(self.by_id(report, "artifacts.crates")[0]["status"], "fail")
        self.assertTrue(self.ready(report)["contracts_built"], "the bytes are valid; reproducibility is a configuration check")
        self.assertFalse(self.ready(report)["configuration_validated"])

    def test_built_contracts_do_not_imply_validated_configuration(self):
        probe = FakeProbe(self.root, **{"cargo metadata": metadata([(r.replace("_", "-"), ["cdylib", "rlib"]) for r in ROLES])})
        self.declare_artifacts()
        report = self.run_preflight(probe)
        ready = self.ready(report)
        self.assertTrue(ready["contracts_built"], report["readiness"])
        self.assertFalse(ready["configuration_validated"])
        self.assertEqual(self.by_id(report, "plan.complete")[0]["status"], "blocked")
        self.assertFalse(ready["deployment_authorized"])

    def test_authorization_requires_every_lock_even_with_complete_plan(self):
        probe = FakeProbe(self.root, environ={"HOME": "/nonexistent-home", "MT7_ALLOW_NETWORK_WRITES": "testnet"},
                          **{"cargo metadata": metadata([(r.replace("_", "-"), ["cdylib"]) for r in ROLES])})
        plan = self.declare_artifacts()
        for c in plan["contracts"].values():
            c["constructor"]["abi_status"] = "decided"
        plan["steps"] = [s for s in plan["steps"] if s["id"] in ("register_artifacts", "verify_artifacts")]
        plan["steps"][0]["depends_on"] = []
        plan["steps"][0].pop("blocked_by", None)  # integration (I-01) assumed done in this case
        plan["network_writes_allowed"] = True
        self.write_plan(plan)
        report = self.run_preflight(probe)
        ready = self.ready(report)
        self.assertTrue(ready["configuration_validated"], report["readiness"])
        self.assertFalse(ready["deployment_authorized"], "identity store is absent")
        self.assertIn("auth.identities_present: blocked", report["readiness"]["deployment_authorized"]["reasons"])
        self.make_private()
        (self.private / "stellar").mkdir(mode=0o700)
        report = self.run_preflight(probe)
        self.assertIn("identity plan unreadable", self.by_id(report, "auth.identities_present")[0]["detail"])
        shutil.copy(INFRA / "identities.json", self.root / "infra/testnet/identities.json")
        report = self.run_preflight(probe)
        self.assertIn("identity aliases missing", self.by_id(report, "auth.identities_present")[0]["detail"])
        (self.private / "stellar" / "identity").mkdir(mode=0o700)
        shutil.copy(INFRA / "identities.json", self.root / "infra/testnet/identities.json")
        for i in json.loads((INFRA / "identities.json").read_text())["identities"]:
            (self.private / "stellar" / "identity" / f"{i['alias']}.toml").write_text("")  # existence only, never read
        report = self.run_preflight(probe)
        self.assertTrue(self.ready(report)["deployment_authorized"], report["readiness"])
        dirty = FakeProbe(self.root, environ=probe.environ, **dict(probe.answers, **{"git status --porcelain": (0, " M x\n", "")}))
        self.assertFalse(self.ready(self.run_preflight(dirty))["deployment_authorized"])
        self.assertFalse(self.ready(self.run_preflight(probe))["deployment_confirmed"], "authorization is not confirmation")

    def test_confirmation_needs_a_consistent_manifest(self):
        report = self.run_preflight(manifest_path=self.tmp / "runs" / "r1" / "manifest.json")
        self.assertEqual(self.by_id(report, "confirm.manifest")[0]["status"], "fail")


class Tools(PreflightCase):
    def test_wrong_rustc_fails_unless_drift_allowed(self):
        probe = FakeProbe(self.root, **{"rustc --version": (0, "rustc 1.99.0\n", "")})
        report = self.run_preflight(probe)
        self.assertEqual(self.by_id(report, "tool.rustc")[0]["status"], "fail")
        self.assertFalse(report["infrastructure_ready"])
        report = self.run_preflight(FakeProbe(self.root, **{"rustc --version": (0, "rustc 1.99.0\n", "")}), allow_version_drift=True)
        self.assertEqual(self.by_id(report, "tool.rustc")[0]["status"], "warn")
        self.assertEqual(self.by_id(report, "toolchain.exact")[0]["status"], "fail", "drift never validates a configuration")

    def test_missing_stellar_cli_fails(self):
        report = self.run_preflight(FakeProbe(self.root, **{"stellar --version": (127, "", "nf")}))
        self.assertEqual(self.by_id(report, "tool.stellar_cli")[0]["status"], "fail")

    def test_stellar_major_out_of_range_fails(self):
        report = self.run_preflight(FakeProbe(self.root, **{"stellar --version": (0, "stellar 29.0.0\nstellar-xdr 29.0.0\n", "")}))
        self.assertEqual(self.by_id(report, "tool.stellar_cli")[0]["status"], "fail")

    def test_missing_wasm_target_fails(self):
        probe = FakeProbe(self.root)
        probe.files = set()
        report = self.run_preflight(probe)
        self.assertEqual(self.by_id(report, "tool.wasm_target")[0]["status"], "fail")
        self.assertIn("rustup target add", self.by_id(report, "tool.wasm_target")[0]["detail"])

    def test_lockfile_mismatch_and_absence(self):
        (self.root / "Cargo.lock").write_text(LOCK_OK.replace('"28.0.2"', '"28.0.1"'))
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "deps.soroban-env-host")[0]["status"], "fail")
        (self.root / "Cargo.lock").unlink()
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "deps.cargo_lock")[0]["status"], "fail")

    def test_toolchain_pin_d10(self):
        self.assertEqual(self.by_id(self.run_preflight(), "deps.toolchain_pin")[0]["status"], "info")
        (self.root / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "1.100.1"\n')
        self.assertEqual(self.by_id(self.run_preflight(), "deps.toolchain_pin")[0]["status"], "pass")
        (self.root / "rust-toolchain.toml").write_text('[toolchain]\nchannel = "stable"\n')
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "deps.toolchain_pin")[0]["status"], "fail")
        self.assertFalse(report["infrastructure_ready"])

    def test_expected_task004_hash_mismatch_fails(self):
        probe = FakeProbe(self.root, **{"cargo metadata": metadata([(r.replace("_", "-"), ["cdylib"]) for r in ROLES])})
        plan = self.declare_artifacts()
        plan["contracts"]["executor"]["expected"]["sha256"] = "0" * 64
        self.write_plan(plan)
        self.assertIn("executor: sha256 differs from the expected TASK-004 artifact",
                      self.by_id(self.run_preflight(probe), "artifacts.files")[0]["detail"])

    def test_artifact_set_integrated_and_sources_pending(self):
        self.declare_artifacts()
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "artifacts.files")[0]["status"], "pass")
        self.assertTrue(self.ready(report)["contracts_built"])
        crates = self.by_id(report, "artifacts.crates")[0]
        self.assertEqual((crates["status"], crates["level"]), ("blocked", "configuration_validated"))
        self.assertIn("I-01", crates["data"]["blocked_by"])

    def test_online_acceptance_criteria(self):
        self.declare_artifacts()

        def probe_with(net, latest, health="healthy"):
            class OnlineProbe(FakeProbe):
                def rpc(self, cfg, method):
                    return {"getHealth": {"status": health}, "getNetwork": net, "getLatestLedger": latest}[method]
            return OnlineProbe(self.root)

        good = {"passphrase": "Test SDF Network ; September 2015", "protocolVersion": 28}
        check = lambda p: self.by_id(self.run_preflight(p, online=True), "network.online")[0]  # noqa: E731
        self.assertEqual(check(probe_with(good, {"sequence": 5, "protocolVersion": 28}))["status"], "pass")
        self.assertIn("protocol 27 < contract interface protocol 28",
                      check(probe_with(dict(good, protocolVersion=27), {"sequence": 5}))["detail"])
        self.assertIn("sequence missing", check(probe_with(good, {}))["detail"])
        self.assertIn("disagree", check(probe_with(good, {"sequence": 5, "protocolVersion": 29}))["detail"])
        self.assertIn("health=unhealthy", check(probe_with(good, {"sequence": 5}, "unhealthy"))["detail"])

    def test_not_a_git_checkout_fails_with_guidance(self):
        report = self.run_preflight(FakeProbe(self.root, **{"git rev-parse HEAD": (128, "", "fatal")}))
        self.assertIn("git metadata", self.by_id(report, "env.git")[0]["detail"])


class Isolation(PreflightCase):
    def test_declared_but_missing_artifact_fails(self):
        plan = self.declare_artifacts()
        (self.root / plan["contracts"]["executor"]["artifact"]).unlink()
        report = self.run_preflight()
        self.assertIn("executor: declared artifact missing", self.by_id(report, "artifacts.files")[0]["detail"])

    def test_stellar_env_vars_reported_by_name_never_value(self):
        probe = FakeProbe(self.root, environ={"HOME": "/x", "STELLAR_ACCOUNT": FAKE_SEED_SHAPE})
        report = self.run_preflight(probe)
        check = self.by_id(report, "env.stellar_vars")[0]
        self.assertEqual(check["status"], "warn")
        self.assertEqual(check["data"]["names"], ["STELLAR_ACCOUNT"])
        self.assertNotIn(FAKE_SEED_SHAPE, json.dumps(report))

    def test_wrong_network_config_fails(self):
        data = self.network_json()
        data["network_passphrase"] = "Public Global Stellar Network ; September 2015"
        self.write_network(data)
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "network.config")[0]["status"], "fail")
        self.assertFalse(report["infrastructure_ready"])

    def test_legacy_in_repo_credential_locations_fail(self):
        (self.root / "infra/testnet/.stellar").mkdir()
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "isolation.legacy_in_repo")[0]["status"], "fail")
        self.assertFalse(report["infrastructure_ready"])

    def test_private_dir_with_loose_permissions_fails(self):
        self.make_private(mode=0o755)
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "network.config")[0]["status"], "fail")
        self.assertIn("permissions too open", self.by_id(report, "network.config")[0]["detail"])

    def test_preflight_never_creates_the_private_dir(self):
        self.run_preflight()
        self.assertFalse(self.private.exists())

    def test_unreviewed_rpc_host_blocks_authorization(self):
        probe = FakeProbe(self.root, environ={"HOME": "/nonexistent-home", "MT7_RPC_URL": "https://rpc.example.org",
                                              "MT7_RPC_EXTRA_ALLOWED_HOSTS": "rpc.example.org"})
        report = self.run_preflight(probe)
        self.assertEqual(self.by_id(report, "auth.rpc_reviewed")[0]["status"], "fail")

    def test_online_check_skipped_by_default_and_uses_probe(self):
        report = self.run_preflight()
        self.assertEqual(self.by_id(report, "network.online")[0]["status"], "skip")

        class OnlineProbe(FakeProbe):
            def rpc(self, cfg, method):
                return {"getHealth": {"status": "healthy"},
                        "getNetwork": {"passphrase": "Public Global Stellar Network ; September 2015", "protocolVersion": 23},
                        "getLatestLedger": {"sequence": 5}}[method]

        report = self.run_preflight(OnlineProbe(self.root), online=True)
        self.assertEqual(self.by_id(report, "network.online")[0]["status"], "fail")


if __name__ == "__main__":
    unittest.main()
