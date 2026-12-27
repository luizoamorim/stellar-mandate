"""Reconciliation with the TASK-004 ABI (Claude A, docs/TASK-004-CONTRACT-INTERFACES.md,
24/12/2026). Values below were read from that document and from the compiled
specs (evidence/task-004/spec/*.json) of the main tree; they are pinned here so
this suite stays offline and independent of the other tree."""

import hashlib
import json
import unittest

from _support import INFRA, ZERO_ACCOUNT, WASM_BYTES

from mandate_testnet import manifest as mf
from mandate_testnet import strkey
from mandate_testnet.config import TESTNET_PASSPHRASE
from mandate_testnet.errors import ArtifactError, CommandFailed, ConfigError, ManifestError
from mandate_testnet.pipeline import PLAN_SCHEMA, Pipeline, constructor_inputs, json_matches, load_plan, salt_for, salt_label

from test_pipeline import PipelineCase

TASK004_SALTS = {
    "demo_identity": ("mandate:testnet:v1:identity", "378959a775ac0e32333ee7fc4df5edbc8dbcebb9126440fd2a4693aa918d3532"),
    "mandate_gate": ("mandate:testnet:v1:gate", "7914230f3c2238227dfcedd783cbf4b9218c9513418cfe126e6317ce2aca338d"),
    "executor": ("mandate:testnet:v1:executor", "daeb27fadbf06a6bdce04a92b381f42fc10629e64db55df648f326b214a48c91"),
    "rwa_token": ("mandate:testnet:v1:rwa-token", "54765086577ea064cd73e8b5e297004533a9a28efb61135bbd95433bbd12bbd5"),
}
TASK004_ARTIFACTS = {
    "mandate_gate": ("mandate_gate.wasm", 13712, "fb237fa9a96dd1567840585e52a6365450e2ad54d13b8480829b71212ea8ed7d"),
    "executor": ("executor.wasm", 3473, "ceee19607dcf6bfaefb21149cbe3338a25409b59a875e017d2e5c33b0c476c1f"),
    "rwa_token": ("rwa_token.wasm", 12218, "60b45ce3cdda1ddec334c0a81ffffb5c8ad82b3c57f4e47d270fe50ea2e7edc3"),
    "demo_identity": ("demo_identity.wasm", 2202, "16d7c3a9a53c54ee44bb32eda3a2e9f93a2e53133e4001de6a3aa988f2360917"),
}
TASK004_CONSTRUCTORS = {
    "demo_identity": ["admin"],
    "mandate_gate": ["cfg"],
    "executor": ["gate"],
    "rwa_token": ["issuer", "compliance", "identity", "decimals", "name", "symbol"],
}
# Shape observed in evidence/task-004/spec/executor.json: an informational line
# printed by the CLI, then a JSON array of SCSpecEntry objects with "type".
REAL_SPEC_SHAPE = "ℹ️  Loading contract spec from file...\n" + json.dumps([
    {"function_v0": {"doc": "", "name": "execute", "inputs": [{"doc": "", "name": "id", "type": "u32"}], "outputs": ["u64"]}},
    {"function_v0": {"doc": "", "name": "__constructor", "inputs": [{"doc": "", "name": "gate", "type": "address"}], "outputs": []}},
], indent=2)


class CommittedPlanMatchesAbi(unittest.TestCase):
    def setUp(self):
        self.plan, _ = load_plan(INFRA / "deploy-plan.json")
        self.steps = {s["id"]: s for s in self.plan["steps"]}

    def test_salts_are_the_published_task004_salts(self):
        for role, (label, salt) in TASK004_SALTS.items():
            self.assertEqual(salt_label(self.plan, role, "v1"), label)
            self.assertEqual(salt_for(self.plan, role, "any-run", "v1"), salt)
            self.assertEqual(hashlib.sha256(label.encode()).hexdigest(), salt)

    def test_namespace_versions_the_deployment(self):
        self.assertNotEqual(salt_for(self.plan, "executor", "r", "v2"), TASK004_SALTS["executor"][1])
        with self.assertRaises(ConfigError):
            salt_for(self.plan, "executor", "r", "../x")

    def test_expected_artifacts_are_the_published_hashes(self):
        """The plan now deploys package v2 (task-005); task-004 stays a separate, intact set."""
        v2 = dict(TASK004_ARTIFACTS, mandate_gate=("mandate_gate.wasm", 15174,
                                                   "f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84"))
        self.assertEqual(self.plan["artifact_set"], "task-005")
        for role, (name, size, sha) in v2.items():
            c = self.plan["contracts"][role]
            self.assertEqual(c["artifact"], f"infra/testnet/artifacts/task-005/{name}")
            self.assertEqual((c["expected"]["sha256"], c["expected"]["size_bytes"]), (sha, size))
            self.assertEqual(c["package"], role.replace("_", "-"))
        v1 = json.loads((INFRA / "artifacts/task-004/artifact-set.json").read_text())
        for role, (name, size, sha) in TASK004_ARTIFACTS.items():
            self.assertEqual((v1["artifacts"][role]["sha256"], v1["artifacts"][role]["size_bytes"]), (sha, size))

    def test_constructor_arguments_follow_the_abi(self):
        for role, params in TASK004_CONSTRUCTORS.items():
            self.assertEqual(self.plan["contracts"][role]["constructor"]["params"], params)
            self.assertEqual(self.plan["contracts"][role]["constructor"]["abi_status"], "decided")
            args = self.steps[f"deploy_{role}"]["stellar_args"]
            tail = args[args.index("--") + 1:]
            self.assertEqual([a[2:] for a in tail[::2]], params, role)

    def test_gate_config_uses_predicted_token_and_executor(self):
        args = self.steps["deploy_mandate_gate"]["stellar_args"]
        cfg = args[args.index("--cfg") + 1]
        self.assertIn('"token":"{out:derive_contract_ids.rwa_token_contract_id}"', cfg)
        self.assertIn('"executor":"{out:derive_contract_ids.executor_contract_id}"', cfg)
        self.assertIn('"issuer":"{out:address_issuer.address}"', cfg)

    def test_token_wiring_and_metadata(self):
        args = self.steps["deploy_rwa_token"]["stellar_args"]
        get = lambda f: args[args.index(f) + 1]  # noqa: E731
        self.assertEqual(get("--compliance"), "{out:record_mandate_gate.contract_id}")
        self.assertEqual(get("--identity"), "{out:record_demo_identity.contract_id}")
        self.assertEqual((get("--decimals"), get("--name"), get("--symbol")), ("0", "Mandate Demo Asset", "MDA"))

    def test_bootstrap_calls_and_reads(self):
        fn = lambda sid: (lambda a: a[a.index("--") + 1])(self.steps[sid]["stellar_args"])  # noqa: E731
        self.assertEqual(fn("set_eligible_holder"), "set_eligible")
        self.assertEqual(fn("mint_initial_balance"), "mint")
        self.assertEqual(fn("approve_shared_allowance"), "approve")
        self.assertEqual(fn("issue_mandate_m01"), "issue")
        self.assertIn("{param:live_until_ledger}", self.steps["approve_shared_allowance"]["stellar_args"])
        self.assertEqual(self.steps["verify_gate_config"]["expect_json"]["value"]["executor"], "{out:record_executor.contract_id}")
        self.assertEqual(self.steps["check_state_m01"]["expect_json"]["value"], {"spent": "0", "seq": 0, "revoked": False, "last_corr": "0"})
        self.assertEqual(sorted(self.steps["issue_mandate_m02"]["blocked_by"]), ["I-02", "P2-ONLINE"])

    def test_predicted_ids_for_the_zero_account(self):
        # Same derivation as stellar contract id wasm (cross-checked with CLI 28.1.0 on 24/12/2026).
        got = {r: strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, s) for r, (_, s) in TASK004_SALTS.items()}
        self.assertEqual(got["executor"], "CB2J6P3NF72OCNJJR66GFI7LSC4VLLXFSYJ66ORI2YP3ETR77LW52J6Z")
        self.assertEqual(len(set(got.values())), 4)


class ErrorMapAndIdentities(unittest.TestCase):
    def test_error_map_matches_the_abi_codes(self):
        m = json.loads((INFRA / "error-map.v1.json").read_text())["map"]
        self.assertEqual(sorted(int(c) for c in m["mandate_gate"]), list(range(1, 19)))
        self.assertEqual((m["mandate_gate"]["10"], m["mandate_gate"]["12"], m["mandate_gate"]["9"]),
                         ("mandate_revoked", "cap_exceeded", "recipient_out_of_scope"))
        self.assertEqual(m["rwa_token"]["101"], "allowance_insufficient")
        self.assertEqual(m["demo_identity"]["1"], "recipient_ineligible")
        self.assertEqual(sorted(m["executor"]), ["901", "902"])

    def test_relayer_identity_d03(self):
        ids = {i["role"]: i for i in json.loads((INFRA / "identities.json").read_text())["identities"]}
        self.assertEqual(len(ids), 8)
        self.assertTrue(ids["relayer"]["tx_source"])
        self.assertFalse(ids["nova"]["tx_source"])
        self.assertFalse(ids["ember"]["tx_source"])


class InterfaceAndArtifactChecks(PipelineCase):
    def plan(self, expected=None, interface=None, extra_steps=()):
        data = self.gate.read_bytes()
        return {
            "schema_version": PLAN_SCHEMA, "phase": 99, "network_writes_allowed": True,
            "salt_scheme": {"label": "mandate:testnet:{namespace}:{component}", "default_namespace": "v2"},
            "contracts": {"gate": {"package": "gate", "artifact": "build/gate.wasm", "salt_component": "gate", "blocked_by": [],
                                   "expected": expected or {"sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)},
                                   "constructor": {"abi_status": "decided", "params": ["gate"]}}},
            "steps": [
                {"id": "register", "kind": "builtin", "builtin": "register_artifacts", "params": {}},
                {"id": "check", "kind": "builtin", "builtin": "check_expected_artifacts", "depends_on": ["register"]},
                {"id": "inspect", "kind": "stellar", "network": "none", "depends_on": ["register"],
                 "stellar_args": ["contract", "info", "interface", "--wasm", "{artifact:gate.path}", "--output", "json"],
                 "capture": {"type": "stdout_file", "path": "{run_dir}/specs/gate.json", "as": "interface_sha256"}},
                {"id": "check_interfaces", "kind": "builtin", "builtin": "check_interfaces", "depends_on": ["inspect"],
                 "params": {"interfaces": {"gate": "{run_dir}/specs/gate.json"}}},
                {"id": "derive", "kind": "builtin", "builtin": "derive_contract_ids",
                 "params": {"deployer_address": "{deployer}", "salts": {"gate": "{salt:gate}"}}},
                *extra_steps,
            ],
        }

    def test_expected_hash_interface_and_label_salt(self):
        beh = dict(self.behavior, interface=json.loads(REAL_SPEC_SHAPE[REAL_SPEC_SHAPE.index("["):]))
        m = self.make(plan=self.plan(), behavior=beh).run()
        self.assertEqual(m["salt_namespace"], "v2", "plan default, never a hidden v1 (N-01)")
        self.assertEqual(m["contracts"]["gate"]["salt_label"], "mandate:testnet:v2:gate")
        self.assertEqual(m["contracts"]["gate"]["salt"], hashlib.sha256(b"mandate:testnet:v2:gate").hexdigest())
        gate = mf.step(m, "derive")["outputs"]["gate_contract_id"]
        self.assertEqual(gate, strkey.contract_id_from_account(
            TESTNET_PASSPHRASE, ZERO_ACCOUNT, hashlib.sha256(b"mandate:testnet:v2:gate").hexdigest()))

    def test_expected_hash_mismatch_aborts(self):
        with self.assertRaisesRegex(ArtifactError, "differs from expected"):
            self.make(plan=self.plan(expected={"sha256": "0" * 64, "size_bytes": len(WASM_BYTES)})).run()

    def test_constructor_mismatch_aborts(self):
        beh = dict(self.behavior, interface=[{"function_v0": {"name": "__constructor", "inputs": [{"name": "token"}, {"name": "gate"}]}}])
        with self.assertRaisesRegex(ArtifactError, "differ from the plan"):
            self.make(plan=self.plan(), behavior=beh).run()

    def test_rebuild_must_reproduce_registered_bytes(self):
        step = {"id": "compare_rebuild", "kind": "builtin", "builtin": "compare_rebuild", "depends_on": ["register"],
                "params": {"rebuilt_dir": str(self.root / "rebuilt")}}
        (self.root / "rebuilt").mkdir()
        (self.root / "rebuilt" / "gate.wasm").write_bytes(WASM_BYTES + b"x")
        with self.assertRaisesRegex(ArtifactError, "not reproducible"):
            self.make(plan=self.plan(extra_steps=[step])).run()

    def test_json_read_with_numeric_strings(self):
        read = {"id": "read_balance", "kind": "stellar", "network": "read", "depends_on": ["derive"],
                "stellar_args": ["contract", "invoke", "--id", "{out:derive.gate_contract_id}", "--source-account", "mt7-deployer",
                                 "--send=no", "--", "balance", "--owner", "{deployer}"],
                "capture": {"type": "json", "as": "value"}, "expect_json": {"value": 1000}}
        beh = dict(self.behavior, interface=[{"function_v0": {"name": "__constructor", "inputs": [{"name": "gate"}]}}])
        m = self.make(plan=self.plan(extra_steps=[read]), behavior=dict(beh, invoke_stdout='"1000"')).run()
        self.assertEqual(mf.step(m, "read_balance")["outputs"]["value"], '"1000"')
        invoke = [c for c in self.calls() if c["argv"][:2] == ["contract", "invoke"]][0]["argv"]
        self.assertIn("--send=no", invoke)
        second = self.make(plan=self.plan(extra_steps=[read]), behavior=dict(beh, invoke_stdout='"999"'), run="r2")
        second.salt_namespace = "v2-r2"  # a second run needs its own instances (N-01)
        with self.assertRaisesRegex(CommandFailed, "returned value value does not match"):
            second.run()
        self.assertTrue(json_matches('"1000"', 1000))
        self.assertTrue(json_matches('{"spent": "0", "seq": 0}', {"spent": 0, "seq": "0"}))
        self.assertFalse(json_matches('"999"', 1000))
        self.assertFalse(json_matches(None, None))
        self.assertTrue(json_matches("null", None))

    def test_namespace_and_parameters_fixed_for_the_run(self):
        plan = self.plan()
        with self.assertRaises(ConfigError):
            Pipeline(plan, "x", self.cfg(environ=self.environ), self.state / "runs" / "rX",
                     {}, {"commit": "0" * 40, "dirty": False}, salt_namespace="../bad")
        with self.assertRaises(ConfigError):
            Pipeline(plan, "x", self.cfg(environ=self.environ), self.state / "runs" / "rX",
                     {}, {"commit": "0" * 40, "dirty": False}, parameters={"live_until_ledger": "soon"})
        beh = dict(self.behavior, interface=[{"function_v0": {"name": "__constructor", "inputs": [{"name": "gate"}]}}])
        pipe = self.make(plan=plan, behavior=beh)
        pipe.parameters = {"live_until_ledger": "51000"}
        pipe.salt_namespace = "v2-c"
        m = pipe.run()
        self.assertEqual((m["salt_namespace"], m["parameters"]), ("v2-c", {"live_until_ledger": "51000"}))
        again = self.make(plan=plan, behavior=beh)
        again.salt_namespace = "v2"
        with self.assertRaisesRegex(ManifestError, "salt namespace differs"):
            again.run(resume=True)
        again = self.make(plan=plan, behavior=beh)
        again.parameters = {"live_until_ledger": "1"}
        with self.assertRaisesRegex(ManifestError, "parameters cannot change"):
            again.run(resume=True)


class InterfaceParser(unittest.TestCase):
    def test_real_cli_output_shape(self):
        self.assertEqual(constructor_inputs(REAL_SPEC_SHAPE), ["gate"])
        with self.assertRaises(ArtifactError):
            constructor_inputs("ℹ️  Loading contract spec from file...\n")


if __name__ == "__main__":
    unittest.main()
