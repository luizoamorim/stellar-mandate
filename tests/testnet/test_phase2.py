"""TASK-007 Phase 2 (offline): binaries as the ABI source, a single canonical
artifact origin, terminal confirmation, public projection and the residual
conditions of the Codex B R1 review."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

from _support import INFRA, SCRIPTS, TempRepo

import fixtures_gen as fx
from mandate_testnet import artifact_set as aset
from mandate_testnet import collector
from mandate_testnet import evidence as ev
from mandate_testnet import scenarios as scn
from mandate_testnet import wasm
from mandate_testnet.errors import ArtifactError, EvidenceError
from mandate_testnet.pipeline import b_prove_executor_wiring, load_plan, plan_status

SET = INFRA / "artifacts" / "task-004"
ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token")
TOOLCHAIN = json.loads((INFRA / "toolchain.json").read_text())


def real(role):
    return (SET / f"{role}.wasm").read_bytes()


class WasmDecoder(unittest.TestCase):
    def test_decoded_abi_equals_committed_reference(self):
        for role in ROLES:
            info = wasm.inspect_contract(real(role))
            self.assertEqual(wasm.normalize_abi(info["spec"]), json.loads((SET / "abi" / f"{role}.json").read_text()), role)
            self.assertEqual(info["env_meta"]["protocol"], 28)
            self.assertEqual(info["meta"]["rsver"], "1.100.1")
            self.assertTrue(info["meta"]["cliver"].startswith("28.1.0#"))

    def test_abi_facts_of_task004(self):
        abi = {r: json.loads((SET / "abi" / f"{r}.json").read_text()) for r in ROLES}
        self.assertEqual(abi["executor"]["functions"]["__constructor"]["inputs"], [["gate", "address"]])
        self.assertEqual(sorted(abi["executor"]["functions"]), ["__constructor", "execute"])
        self.assertIn(["WrongWiring", 902], abi["executor"]["errors"]["ExecError"])
        self.assertEqual(abi["mandate_gate"]["functions"]["__constructor"]["inputs"], [["cfg", {"udt": "Config"}]])
        self.assertEqual(abi["mandate_gate"]["structs"]["Config"], [["executor", "address"], ["issuer", "address"], ["token", "address"]])
        self.assertEqual([c[1] for c in abi["mandate_gate"]["errors"]["GateError"]], list(range(1, 19)))
        self.assertEqual(abi["rwa_token"]["functions"]["__constructor"]["inputs"],
                         [["issuer", "address"], ["compliance", "address"], ["identity", "address"],
                          ["decimals", "u32"], ["name", "string"], ["symbol", "string"]])
        self.assertEqual(abi["mandate_gate"]["events"], {}, "the Gate emits no mandate events yet (E-01)")

    def test_malformed_modules_refused(self):
        good = real("executor")
        cases = {
            "unknown section id": b"\x00asm\x01\x00\x00\x00" + bytes([0x2A]) + b"\x00" * 69,
            "section exceeds": good[:8] + bytes([1, 0x7F]) + b"\x00" * 4,
            "truncated LEB128": good[:8] + bytes([1, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF]),
            "missing section": good[:8],
            "magic": b"\x7fELF" + good[4:],
        }
        for label, data in cases.items():
            with self.assertRaises(ArtifactError, msg=label):
                wasm.inspect_contract(data)
        # Only the section id is wrong: a well-formed empty section 42 appended to a real module.
        with self.assertRaisesRegex(ArtifactError, "unknown section id 42"):
            wasm.inspect_contract(good + bytes([0x2A, 0x00]))

    def test_type_and_extra_function_differences_are_reported(self):
        ref = json.loads((SET / "abi" / "executor.json").read_text())
        changed = copy.deepcopy(ref)
        changed["functions"]["__constructor"]["inputs"] = [["gate", "u32"]]
        changed["functions"]["set_gate"] = {"inputs": [], "outputs": []}
        changed["errors"]["ExecError"] = [["NotConsumed", 901]]
        diffs = "\n".join(wasm.abi_differences(ref, changed))
        self.assertIn("functions.__constructor", diffs)
        self.assertIn("functions.set_gate: unexpected", diffs)
        self.assertIn("errors.ExecError", diffs)


class ArtifactSet(TempRepo):
    def test_committed_set_verifies_from_scratch(self):
        self.assertEqual(aset.verify_set(INFRA, "task-004", TOOLCHAIN), [])
        data = aset.load_set(INFRA, "task-004")
        self.assertEqual(data["status"], "candidate")
        self.assertEqual(data["protocol"], 28)

    def test_plan_expected_hashes_come_from_the_set(self):
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        data = aset.load_set(INFRA, plan["artifact_set"])
        for role in ROLES:
            c = plan["contracts"][role]
            self.assertEqual(c["artifact"], f"infra/testnet/artifacts/{plan['artifact_set']}/{role}.wasm")
            self.assertEqual((c["expected"]["sha256"], c["expected"]["size_bytes"]),
                             (data["artifacts"][role]["sha256"], data["artifacts"][role]["size_bytes"]))

    def copy_set(self):
        infra = self.root / "infra" / "testnet"
        shutil.copytree(INFRA / "artifacts", infra / "artifacts")
        return infra

    def test_tampering_detected(self):
        infra = self.copy_set()
        (infra / "artifacts/task-004/executor.wasm").write_bytes(real("executor") + b"\x00")
        self.assertIn("executor: bytes differ", "\n".join(aset.verify_set(infra, "task-004")))
        infra2 = self.tmp / "other"
        shutil.copytree(INFRA / "artifacts", infra2 / "artifacts")
        abi = infra2 / "artifacts/task-004/abi/rwa_token.json"
        abi.write_text(abi.read_text().replace('"MDA"', '"MDA"').replace("approve", "approve2"))
        self.assertIn("rwa_token: reference ABI file differs", "\n".join(aset.verify_set(infra2, "task-004")))

    def test_import_requires_published_hashes_and_valid_modules(self):
        src = self.tmp / "src"
        src.mkdir()
        lines = []
        for role in ROLES:
            (src / f"{role}.wasm").write_bytes(real(role))
            lines.append(f"{hashlib.sha256(real(role)).hexdigest()}  {role}.wasm  {len(real(role))} bytes")
        expected = self.tmp / "artifacts.txt"
        expected.write_text("\n".join(lines) + "\n")
        infra = self.root / "infra" / "testnet"
        m = aset.import_set("task-005", src, expected, infra, {"task": "TASK-005 (rehearsal with TASK-004 bytes)"}, now="2026-12-24T00:00:00Z")
        self.assertEqual(m["id"], "task-005")
        self.assertEqual(aset.verify_set(infra, "task-005"), [])
        expected.write_text(expected.read_text().replace(lines[2][:4], "0000", 1))
        with self.assertRaisesRegex(ArtifactError, "does not match the expected"):
            aset.import_set("task-005", src, expected, infra, {})
        with self.assertRaises(ArtifactError):
            aset.set_dir(infra, "../evil")

    def test_cli_abi_extract_and_diff(self):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        mt7 = str(SCRIPTS / "mt7")
        out = subprocess.run([mt7, "abi", "extract", str(SET / "executor.wasm")], capture_output=True, text=True, env=env)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(json.loads(out.stdout)["abi"], json.loads((SET / "abi/executor.json").read_text()))
        ok = subprocess.run([mt7, "abi", "diff", str(SET / "abi/executor.json"), str(SET / "executor.wasm")], env=env, capture_output=True)
        self.assertEqual(ok.returncode, 0)
        bad = subprocess.run([mt7, "abi", "diff", str(SET / "abi/executor.json"), str(SET / "rwa_token.wasm")], env=env, capture_output=True)
        self.assertEqual(bad.returncode, 10)
        self.assertEqual(subprocess.run([mt7, "artifacts", "check-set", "--set-id", "task-004"], env=env).returncode, 0)


class Collector(TempRepo):
    TX = "ab" * 32

    def test_terminal_response_rules(self):
        ok = collector.terminal_from_response({"status": "SUCCESS", "txHash": self.TX, "ledger": 10, "latestLedger": 12}, self.TX)
        self.assertEqual((ok["status"], ok["ledger"]), ("SUCCESS", 10))
        for resp, fragment in (({"status": "PENDING", "latestLedger": 1}, "status"),
                               ({"status": "SUCCESS", "txHash": "cd" * 32, "ledger": 1, "latestLedger": 2}, "txHash differs"),
                               ({"status": "FAILED", "txHash": self.TX, "latestLedger": 3}, "inclusion ledger"),
                               ({"status": "SUCCESS", "txHash": self.TX, "ledger": 9, "latestLedger": 3}, "newer than latestLedger"),
                               ({"status": "NOT_FOUND", "ledger": 2, "latestLedger": 3}, "cannot carry"),
                               ({"status": "NOT_FOUND"}, "latestLedger"),
                               ({"status": "SUCCESS", "ledger": 3, "latestLedger": 4}, "binding not demonstrable")):
            with self.assertRaisesRegex(EvidenceError, fragment):
                collector.terminal_from_response(resp, self.TX)

    def test_digest_is_canonical_and_stored_privately(self):
        a = {"status": "SUCCESS", "ledger": 10, "latestLedger": 12, "txHash": self.TX}
        b = dict(reversed(list(a.items())))
        self.assertEqual(collector.canonical_response(a)[1], collector.canonical_response(b)[1])
        digest = collector.store_response(self.tmp / "responses", a)
        self.assertEqual(os.stat(self.tmp / "responses" / f"{digest}.json").st_mode & 0o777, 0o600)

    def test_gate_state_mapping(self):
        self.assertEqual(collector.gate_state_to_mandate("M-01", {"spent": "100", "seq": 2, "revoked": False, "last_corr": "77"}),
                         {"id": "M-01", "consumed": "100", "sequence": 2, "revoked": False, "last_corr": "77"})
        with self.assertRaisesRegex(EvidenceError, "never read as zero"):
            collector.gate_state_to_mandate("M-01", None)

    def test_polling_is_bounded(self):
        calls = []
        resp = collector.poll(lambda h: calls.append(h) or {"status": "NOT_FOUND", "latestLedger": 1}, self.TX, 3, lambda s: None, 0)
        self.assertEqual((len(calls), resp["status"]), (3, "NOT_FOUND"))


class Publication(TempRepo):
    def setUp(self):
        super().setUp()
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")
        self.docs = list(fx.evidence_docs().values()) + [fx.revoke_doc()]
        self.responses = INFRA / "examples" / "responses"

    def test_confirmations_verified_against_stored_responses(self):
        self.assertEqual(ev.verify_confirmations(self.docs, self.responses), [])
        self.assertTrue(ev.verify_confirmations(self.docs, None))
        tampered = self.tmp / "responses"
        shutil.copytree(self.responses, tampered)
        cited = next(d["transaction"]["confirmation"]["response_sha256"] for d in self.docs if d.get("transaction"))
        victim = tampered / f"{cited}.json"
        data = json.loads(victim.read_text())
        data["ledger"] = data["ledger"] + 1
        victim.write_text(json.dumps(data))
        self.assertTrue(any("mismatch" in p or "does not confirm" in p for p in ev.verify_confirmations(self.docs, tampered)))
        # Same status, ledger and hash; another field changed: only the digest catches it.
        shutil.rmtree(tampered)
        shutil.copytree(self.responses, tampered)
        for path in tampered.glob("*.json"):
            data = json.loads(path.read_text())
            data["applicationOrder"] = 2
            path.write_text(json.dumps(data))
        problems = ev.verify_confirmations(self.docs, tampered)
        self.assertTrue(problems and all("digest mismatch" in p for p in problems))
        self.assertEqual(len(problems), sum(1 for d in self.docs if d["evidence_class"] in ev.TX_CLASSES))

    def test_public_projection_only_terminal_and_recomputed(self):
        feed = json.loads((INFRA / "examples/feed.fixture.json").read_text())
        pub = ev.public_projection(feed)
        self.assertEqual(ev.validate_feed(pub, allow_fixtures=True, spec=self.spec, public=True), [])
        self.assertEqual(pub["provenance_summary"]["classes_present"], ["transaction_failed", "transaction_succeeded"])
        c = next(s for s in pub["scenarios"] if s["id"] == "C")
        step5 = next(st for st in c["steps"] if st["n"] == 5)
        self.assertIsNone(step5["ordering_verified"], "the pre-signed order is not public: ordering not demonstrated")
        self.assertIsNone(step5["order_binding_verified"])
        smuggled = copy.deepcopy(pub)
        smuggled["scenarios"][2]["steps"][5]["evidence"] = copy.deepcopy(
            next(st for st in next(s for s in feed["scenarios"] if s["id"] == "C")["steps"] if st["n"] == 6)["evidence"])
        self.assertIn("non-terminal class", "\n".join(ev.validate_feed(smuggled, allow_fixtures=True, spec=self.spec, public=True)))
        self.assertIn("not a public projection", "\n".join(ev.validate_feed(feed, allow_fixtures=True, public=True)))

    def test_reviewer_repro_changed_fact_refused(self):
        """Codex B R1 §8: amount of C.1 changed from 50 to 51 was accepted by validate_feed."""
        feed = json.loads((INFRA / "examples/feed.fixture.json").read_text())
        feed["scenarios"][2]["steps"][0]["amount"] = "51"
        self.assertIn("amount '51' differs from the specification", "\n".join(ev.validate_feed(feed, allow_fixtures=True, spec=self.spec)))
        feed = json.loads((INFRA / "examples/feed.fixture.json").read_text())
        feed["scenarios"][1]["expected_final"]["holder_balance"] = "801"
        self.assertIn("expected_final differs", "\n".join(ev.validate_feed(feed, allow_fixtures=True, spec=self.spec)))

    def test_committed_public_feed_is_empty_and_intact(self):
        path = INFRA / "public" / "feed.v1.json"
        feed = json.loads(path.read_text())
        self.assertEqual(ev.validate_feed(feed, spec=self.spec, public=True), [])
        self.assertEqual((feed["feed_kind"], feed["projection"], feed["deployments"]), ("empty", "public_confirmed", []))
        digest = (INFRA / "public" / "feed.v1.json.sha256").read_text().split()[0]
        self.assertEqual(digest, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_scenario_a_is_local_only(self):
        feed = json.loads((INFRA / "examples/feed.fixture.json").read_text())
        a = feed["scenarios"][0]
        self.assertEqual(a["profile"], "local_only")
        entry = copy.deepcopy(feed["scenarios"][2]["steps"][0]["evidence"][0])
        entry["actor"] = "nova"
        a["steps"][0]["evidence"] = [entry]
        self.assertIn("local_only", "\n".join(ev.validate_feed(feed, allow_fixtures=True)))

    def test_deployment_commitments(self):
        plan = json.loads((INFRA / "deploy-plan.json").read_text())
        m = fx.fixture_manifest(plan)
        explorer = fx.EXPLORER
        with self.assertRaisesRegex(EvidenceError, "plan changed"):
            ev._deployment_record(m, plan, explorer, plan_sha256="0" * 64, fixture=True)
        real_run = copy.deepcopy(m)
        real_run["git"]["dirty"] = True
        with self.assertRaisesRegex(EvidenceError, "clean git tree"):
            ev._deployment_record(real_run, plan, explorer, fixture=False)
        wrong = copy.deepcopy(m)
        wrong["contracts"]["executor"]["wasm_hash"] = "0" * 64
        with self.assertRaisesRegex(EvidenceError, "installed wasm hash differs"):
            ev._deployment_record(wrong, plan, explorer, fixture=True)
        twin = fx.fixture_manifest(plan, "fixture-run-x", namespace=m["salt_namespace"])  # valid, same instances
        docs = self.docs[:1]
        with self.assertRaisesRegex(EvidenceError, "share a salt namespace"):
            ev.build_feed(self.spec, docs, json.loads((INFRA / "identities.json").read_text()), [m, twin], plan, explorer,
                          allow_fixtures=True, error_map=fx.ERROR_MAP)


class ExecutorWiringProof(unittest.TestCase):
    G, E, T = (fx.contract_ids()[r] for r in ("mandate_gate", "executor", "rwa_token"))

    def pipe(self, command, abi=None):
        manifest = {"steps": [{"id": "deploy_executor", "command": command}]}
        cfg = SimpleNamespace(repo_root=INFRA.parents[1])
        plan = {"artifact_set": "task-004"}
        return SimpleNamespace(manifest=manifest, cfg=cfg, plan=plan)

    def params(self, executor=None, token=None):
        return {"gate_config": json.dumps({"issuer": fx.ZERO_ACCOUNT, "token": token or self.T, "executor": executor or self.E}),
                "executor_id": self.E, "token_id": self.T, "gate_id": self.G}

    def test_proof_from_verified_facts(self):
        out = b_prove_executor_wiring(self.pipe(["stellar", "contract", "deploy", "--", "--gate", self.G]), {}, self.params())
        self.assertEqual(out, {"proof": "code+constructor+creation+gate_config"})

    def test_proof_refused_when_any_fact_disagrees(self):
        with self.assertRaisesRegex(ArtifactError, "--gate"):
            b_prove_executor_wiring(self.pipe(["stellar", "contract", "deploy", "--", "--gate", self.T]), {}, self.params())
        with self.assertRaisesRegex(ArtifactError, "Gate.config"):
            b_prove_executor_wiring(self.pipe(["--gate", self.G]), {}, self.params(executor=self.T))


class PlanCompleteness(unittest.TestCase):
    def test_no_incomplete_command_and_only_external_blockers(self):
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        st = plan_status(plan)
        self.assertEqual(st["incomplete_steps"], [])
        self.assertEqual(st["blocked_contracts"], [])
        self.assertEqual(st["undecided_constructor_abi"], [])
        self.assertEqual(st["blockers"], ["I-01", "I-02", "I-03", "I-04", "P2-IDENTITIES", "P2-ONLINE"])
        self.assertFalse(plan["network_writes_allowed"])
        ids = [s["id"] for s in plan["steps"]]
        self.assertNotIn("verify_executor_instance", ids, "no fictitious call to the Executor")
        self.assertLess(ids.index("prove_executor_wiring"), ids.index("set_eligible_holder"))


if __name__ == "__main__":
    unittest.main()
