"""TASK-007 Phase 2 R1 (offline): official v2 package as artifact set task-005,
the three P0 of the Codex B Phase 2 review (binding, strict proofs,
conservative unknowns), full event ABI, bootstrap coherence, Gate event
ingestion (schema v1) and atomic feed delivery (C-01 proposal)."""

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
from mandate_testnet import events as gev
from mandate_testnet import evidence as ev
from mandate_testnet import manifest as mf
from mandate_testnet import scenarios as scn
from mandate_testnet import wasm
from mandate_testnet.errors import ArtifactError, EvidenceError
from mandate_testnet.pipeline import b_check_bootstrap_coherence, load_plan, plan_status

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "data" / "mandate-interfaces-v2"
SUMS_PIN = "3cd365e5b06815421fd3a67d3a493224a55d2d23a67861450a99c9eccfe9e81c"
GATE_V2 = "f7871d1a4aff5d311c15eb68a58d6007edd34c2ad5df06249691784fe2fc7b84"
TASK004_FINGERPRINT = "3265e17f20d9a5a7dda6bbe7ec7110b6c54842839019527a74457df7a51a1716"
ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token")


def fingerprint(directory: Path) -> str:
    lines = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p}\n"
                    for p in sorted(directory.rglob("*")) if p.is_file())
    return hashlib.sha256(lines.encode()).hexdigest()


class PackageV2(TempRepo):
    def package(self):
        """Rebuild the official package from the vendored files + the set's wasm."""
        self._n = getattr(self, "_n", 0) + 1
        pkg = self.tmp / f"v2-{self._n}"
        shutil.copytree(VENDOR, pkg)
        (pkg / "wasm").mkdir()
        for role in ROLES:
            shutil.copy(INFRA / "artifacts/task-005" / f"{role}.wasm", pkg / "wasm" / f"{role}.wasm")
        return pkg

    def resum(self, pkg):
        lines = [f"{hashlib.sha256((pkg / rel).read_bytes()).hexdigest()}  {rel}"
                 for rel in sorted(aset.parse_sums((pkg / "SHA256SUMS").read_text()))]
        (pkg / "SHA256SUMS").write_text("\n".join(lines) + "\n")
        return hashlib.sha256((pkg / "SHA256SUMS").read_bytes()).hexdigest()

    def do_import(self, pkg, pin=SUMS_PIN, set_id="task-005"):
        return aset.import_package(set_id, pkg, self.root / "infra" / "testnet", pin, {"task": "TASK-005"},
                                   events_schema_version=1, now="2026-12-25T00:00:00Z")

    def test_import_is_reproducible_and_source_untouched(self):
        pkg = self.package()
        before = fingerprint(pkg)
        m = self.do_import(pkg)
        self.assertEqual(fingerprint(pkg), before, "the source package is only read")
        committed = json.loads((INFRA / "artifacts/task-005/artifact-set.json").read_text())
        for k in ("imported_at", "source"):
            m.pop(k)
            committed.pop(k)
        self.assertEqual(m, committed, "re-import reproduces the committed task-005 set")
        for role in ROLES:
            self.assertEqual((self.root / "infra/testnet/artifacts/task-005/abi" / f"{role}.json").read_text(),
                             (INFRA / "artifacts/task-005/abi" / f"{role}.json").read_text())
        self.assertEqual(m["artifacts"]["mandate_gate"]["sha256"], GATE_V2)
        self.assertEqual((m["package"]["version"], m["package"]["events_schema_version"], m["package"]["files_verified"]), ("v2", 1, 17))
        self.assertFalse(m["package"]["network_validated"])

    def test_refusals(self):
        with self.assertRaisesRegex(ArtifactError, "differs from the pinned value"):
            self.do_import(self.package(), pin="0" * 64)
        pkg = self.package()
        (pkg / "spec/executor.rs").write_text("tampered")
        with self.assertRaisesRegex(ArtifactError, "spec/executor.rs: digest differs"):
            self.do_import(pkg)
        cases = {
            "manifest wasm sha256 differs": lambda m: m["contracts"][0]["wasm"].update(sha256="0" * 64),
            "event descriptions differ": lambda m: m["contracts"][0]["events"].__setitem__(0, m["contracts"][0]["events"][0].replace("u32", "u64", 1)),
            "not SHA-256 of its label": lambda m: m["deployment"]["salts"]["gate"].update(label="mandate:testnet:v1:gatex"),
            "schema must be": lambda m: m.update(schema="other/1"),
        }
        for fragment, mutate in cases.items():
            pkg = self.package()
            data = json.loads((pkg / "manifest.json").read_text())
            mutate(data)
            (pkg / "manifest.json").write_text(json.dumps(data))
            with self.assertRaisesRegex(ArtifactError, fragment):
                self.do_import(pkg, pin=self.resum(pkg))
        pkg = self.package()
        spec = json.loads((pkg / "spec/mandate_gate.json").read_text())
        for e in spec:
            if "event_v0" in e and e["event_v0"]["name"] == "MandateExecuted":
                e["event_v0"]["params"][3]["type"] = "u64"
        (pkg / "spec/mandate_gate.json").write_text(json.dumps(spec))
        man = json.loads((pkg / "manifest.json").read_text())
        man["contracts"][0]["spec_json"]["sha256"] = hashlib.sha256((pkg / "spec/mandate_gate.json").read_bytes()).hexdigest()
        (pkg / "manifest.json").write_text(json.dumps(man))
        with self.assertRaisesRegex(ArtifactError, "binary ABI differs from the package spec"):
            self.do_import(pkg, pin=self.resum(pkg))

    def test_task004_preserved_byte_for_byte(self):
        listing = "".join(f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.relative_to(INFRA.parents[1])}\n"
                          for p in sorted((INFRA / "artifacts/task-004").rglob("*")) if p.is_file())
        self.assertEqual(hashlib.sha256(listing.encode()).hexdigest(), TASK004_FINGERPRINT)
        self.assertEqual(aset.verify_set(INFRA, "task-004"), [])
        self.assertEqual(aset.abi_format_of(INFRA, "task-004"), 1)
        self.assertEqual(aset.abi_format_of(INFRA, "task-005"), 2)
        self.assertEqual(aset.verify_set(INFRA, "task-005", json.loads((INFRA / "toolchain.json").read_text())), [])

    def test_cli_import_package_refuses_wrong_pin(self):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        r = subprocess.run([str(SCRIPTS / "mt7"), "--repo-root", str(self.root), "artifacts", "import-package", "--set-id", "task-005",
                            "--package", str(self.package()), "--sums-sha256", "1" * 64, "--events-schema-version", "1",
                            "--task", "TASK-005", "--source-document", "x"], env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 10, r.stderr)


class EventAbi(unittest.TestCase):
    def setUp(self):
        self.ref = json.loads((INFRA / "artifacts/task-005/abi/mandate_gate.json").read_text())

    def test_v2_gate_events_are_exactly_documented(self):
        ev_ = self.ref["events"]
        self.assertEqual(ev_["MandateExecuted"], {"prefix_topics": ["mandate_executed"], "data_format": "map",
                                                  "params": [["id", "u32", "topic_list"], ["v", "u32", "data"],
                                                             ["seq_after", "u32", "data"], ["amount", "i128", "data"]]})
        self.assertEqual(sorted(ev_), ["MandateExecuted", "MandateIssued", "MandateRevoked"])

    def test_every_event_dimension_is_compared(self):
        def mutated(fn):
            m = copy.deepcopy(self.ref)
            fn(m["events"]["MandateIssued"])
            return "\n".join(wasm.abi_differences(self.ref, m))
        self.assertIn("MandateIssued", mutated(lambda e: e["params"][0].__setitem__(1, "address")))          # type
        self.assertIn("MandateIssued", mutated(lambda e: e["params"].reverse()))                             # order
        self.assertIn("MandateIssued", mutated(lambda e: e["params"][1].__setitem__(2, "topic_list")))        # location
        self.assertIn("MandateIssued", mutated(lambda e: e.__setitem__("prefix_topics", ["mandate_made"])))  # prefix
        self.assertIn("MandateIssued", mutated(lambda e: e.__setitem__("data_format", "vec")))               # data format

    def test_format_1_hides_what_format_2_catches(self):
        info = wasm.inspect_contract((INFRA / "artifacts/task-005/mandate_gate.wasm").read_bytes())
        entries = copy.deepcopy(info["spec"])
        for e in entries:
            if e["kind"] == "event" and e["name"] == "MandateIssued":
                e["params"][0]["type"] = "address"
        v1a, v1b = wasm.normalize_abi(info["spec"], 1), wasm.normalize_abi(entries, 1)
        self.assertEqual(wasm.abi_differences(v1a, v1b), [], "format 1 compared names only (R1 finding)")
        self.assertTrue(wasm.abi_differences(wasm.normalize_abi(info["spec"], 2), wasm.normalize_abi(entries, 2)))
        self.assertEqual(wasm.detect_format(json.loads((INFRA / "artifacts/task-004/abi/rwa_token.json").read_text())), 1)
        self.assertEqual(wasm.detect_format(self.ref), 2)


class PlanV2(unittest.TestCase):
    def setUp(self):
        self.plan, _ = load_plan(INFRA / "deploy-plan.json")
        self.steps = {s["id"]: s for s in self.plan["steps"]}

    def test_plan_targets_task005_with_own_namespace(self):
        self.assertEqual(self.plan["artifact_set"], "task-005")
        self.assertEqual(self.plan["salt_scheme"]["default_namespace"], "v2")
        self.assertEqual(self.plan["contracts"]["mandate_gate"]["expected"]["sha256"], GATE_V2)
        st = plan_status(self.plan)
        self.assertEqual(st["blockers"], ["I-01", "I-02", "I-03", "I-04", "P2-IDENTITIES", "P2-ONLINE"])
        self.assertEqual(st["incomplete_steps"], [])
        self.assertFalse(self.plan["network_writes_allowed"])

    def test_grants_and_coherence_in_bootstrap(self):
        for n, agent in ((1, "nova"), (2, "ember")):
            want = self.steps[f"check_grant_m0{n}"]["expect_json"]["value"]
            self.assertEqual(want, {"principal": "{out:address_holder.address}", "agent": f"{{out:address_{agent}.address}}",
                                    "payee": "{out:address_atlas_fund.address}", "cap": "200", "expires": "{param:mandate_expires}"})
        coh = self.steps["check_bootstrap_coherence"]
        self.assertIn("check_grant_m02", coh["depends_on"])
        self.assertEqual(coh["params"]["approve_step"], "approve_shared_allowance")


class BootstrapCoherence(unittest.TestCase):
    def pipe(self, approve_status="succeeded", conf_status="SUCCESS", live_arg="70000"):
        manifest = {"steps": [{"id": "approve_shared_allowance", "status": approve_status,
                               "command": ["stellar", "contract", "invoke", "--", "approve", "--live_until_ledger", live_arg],
                               "attempts_log": [{"confirmation": {"status": conf_status}}]}]}
        return SimpleNamespace(manifest=manifest)

    def params(self, **over):
        g = lambda agent: json.dumps({"principal": "GH", "agent": agent, "payee": "GA", "cap": "200", "expires": 60000})  # noqa: E731
        st = json.dumps({"spent": "0", "seq": 0, "revoked": False, "last_corr": "0"})
        p = {"approve_step": "approve_shared_allowance", "live_until_ledger": "70000", "mandate_expires": "60000",
             "balance": '"1000"', "supply": '"1000"', "allowance": '"400"', "grants": [g("GN"), g("GE")], "states": [st, st]}
        p.update(over)
        return p

    def test_coherent(self):
        self.assertEqual(b_check_bootstrap_coherence(self.pipe(), {}, self.params()), {"coherent": "true"})

    def test_each_incoherence_refused(self):
        g = lambda **kw: json.dumps(dict({"principal": "GH", "agent": "GN", "payee": "GA", "cap": "200", "expires": 60000}, **kw))  # noqa: E731
        cases = [
            (self.pipe(approve_status="unknown"), self.params(), "not confirmed SUCCESS"),
            (self.pipe(conf_status="FAILED"), self.params(), "not confirmed SUCCESS"),
            (self.pipe(live_arg="1"), self.params(), "did not carry live_until_ledger"),
            (self.pipe(live_arg="50000"), self.params(live_until_ledger="50000"), "before the mandates"),
            (self.pipe(), self.params(balance='"900"'), "equal the total supply"),
            (self.pipe(), self.params(allowance='"300"'), "sum of the mandate caps"),
            (self.pipe(), self.params(grants=[g(), g()]), "its own agent"),
            (self.pipe(), self.params(grants=[g(), g(agent="GE", payee="GV")]), "share principal and payee"),
            (self.pipe(), self.params(grants=[g(), g(agent="GE", expires=1)]), "expires differently"),
            (self.pipe(), self.params(states=[json.dumps({"spent": "5", "seq": 1, "revoked": False, "last_corr": "1"})] * 2), "spent 0, seq 0"),
            (self.pipe(), self.params(grants=["null", "null"]), "missing or malformed"),
        ]
        for pipe, params, fragment in cases:
            with self.assertRaisesRegex(ArtifactError, fragment):
                b_check_bootstrap_coherence(pipe, {}, params)


class BindingRecords(unittest.TestCase):
    TX = "ab" * 32
    NET = {"passphrase_sha256": ev.TESTNET_PASSPHRASE_SHA256, "rpc_host": "soroban-testnet.stellar.org"}

    def record(self, **over):
        resp = {"status": "SUCCESS", "txHash": self.TX, "ledger": 10, "latestLedger": 12}
        args = dict(run_id="r1", step="deploy_gate", attempt=2, network=self.NET, tx_hash=self.TX, hash_source="cli_output",
                    response=resp, bound_by="pipeline")
        args.update(over)
        return collector.build_record(**args)

    def check(self, rec, **over):
        args = dict(run_id="r1", step="deploy_gate", attempt=2, network=self.NET, tx_hash=self.TX, status="SUCCESS", ledger=10)
        args.update(over)
        return "\n".join(collector.verify_record(rec, **args))

    def test_valid_record(self):
        self.assertEqual(self.check(self.record()), "")

    def test_every_link_is_checked(self):
        self.assertIn("attempt", self.check(self.record(), attempt=1), "a response from attempt 2 cannot prove attempt 1")
        self.assertIn("run_id", self.check(self.record(), run_id="r2"))
        self.assertIn("step", self.check(self.record(), step="upload_gate"))
        self.assertIn("network differs", self.check(self.record(), network={"passphrase_sha256": "0" * 64, "rpc_host": "x"}))
        self.assertIn("request hash", self.check(self.record(), tx_hash="cd" * 32))
        self.assertIn("no independent proof", self.check(self.record(hash_source="operator")))
        self.assertIn("status", self.check(self.record(), status="FAILED"))
        self.assertIn("ledger", self.check(self.record(), ledger=11))
        tampered = self.record()
        tampered["response"]["ledger"] = 11
        self.assertIn("digest mismatch", self.check(tampered))
        self.assertIn("missing", self.check(None))


def gate_event(name, mid, data, *, tx, ledger, eid, contract=None, success=True, etype="contract", v=1):
    entries = [{"key": {"symbol": "v"}, "val": {"u32": v}}]
    for k, val in data.items():
        entries.append({"key": {"symbol": k}, "val": {"i128": str(val)} if k == "amount" else {"u32": val}})
    return {"type": etype, "contractId": contract, "txHash": tx, "ledger": ledger, "id": eid,
            "inSuccessfulContractCall": success, "topicJson": [{"symbol": name}, {"u32": mid}], "valueJson": {"map": entries}}


class GateEventsBase(TempRepo):
    """Scenario C history: issue 1, issue 2, Nova 50, Ember 50, revoke 2, Nova 50.
    Helpers only (no tests), shared with test_phase2_r2."""
    GATE = fx.contract_ids()["mandate_gate"]
    TOKEN = fx.contract_ids()["rwa_token"]
    NET = ev.TESTNET_PASSPHRASE_SHA256

    def tx(self, n):
        return hashlib.sha256(f"tx{n}".encode()).hexdigest()

    def history(self):
        G = self.GATE
        return [
            gate_event("mandate_issued", 1, {"expires": 60000}, tx=self.tx(1), ledger=101, eid="0000000101-0001", contract=G),
            gate_event("mandate_issued", 2, {"expires": 60000}, tx=self.tx(2), ledger=102, eid="0000000102-0001", contract=G),
            gate_event("mandate_executed", 1, {"seq_after": 1, "amount": 50}, tx=self.tx(3), ledger=103, eid="0000000103-0001", contract=G),
            {"type": "contract", "contractId": self.TOKEN, "txHash": self.tx(3), "ledger": 103, "id": "0000000103-0002",
             "inSuccessfulContractCall": True, "topicJson": [{"symbol": "transfer"}], "valueJson": {"i128": "50"}},
            gate_event("mandate_executed", 2, {"seq_after": 1, "amount": 50}, tx=self.tx(4), ledger=104, eid="0000000104-0001", contract=G),
            gate_event("mandate_revoked", 2, {"seq": 1}, tx=self.tx(5), ledger=105, eid="0000000105-0001", contract=G),
            gate_event("mandate_executed", 1, {"seq_after": 2, "amount": 50}, tx=self.tx(6), ledger=106, eid="0000000106-0001", contract=G),
        ]

    def confirmed(self):
        return {self.tx(n): 100 + n for n in range(1, 7)}

    def ingestor(self, directory=None, **kw):
        return gev.Ingestor(directory or self.tmp / "events", network_sha256=self.NET, gate_id=self.GATE,
                            confirmed=kw.pop("confirmed", self.confirmed()), **kw)

    def views(self):
        grant = {"expires": 60000}
        return ({1: grant, 2: grant},
                {1: {"spent": "100", "seq": 2, "revoked": False, "last_corr": "9"}, 2: {"spent": "50", "seq": 1, "revoked": True, "last_corr": "8"}})

    def decode(self, e):
        return gev.decode(e, network_sha256=self.NET, gate_id=self.GATE, confirmed=self.confirmed())


class GateEvents(GateEventsBase):
    """(R2: the ingestor is durable per (network, Gate) and records rejections;
    acceptance conditions are asserted on `decode` and on the rejection log.)"""

    def test_history_ingests_and_reconciles(self):
        ing = self.ingestor()
        self.assertEqual(ing.ingest_page(self.history(), from_cursor=None, next_cursor="c1")["added"], 6,
                         "token events are not Gate history")
        grants, states = self.views()
        self.assertEqual(gev.reconcile(ing.events(), grants, states, ing.rejections()), [])
        self.assertEqual(ing.events()[2]["data"], {"seq_after": 1, "amount": "50"})

    def test_pages_overlap_split_and_resume(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:3], from_cursor=None, next_cursor="A")
        resumed = self.ingestor()  # restored from disk, proofs revalidated
        self.assertEqual(resumed.cursor, "A")
        self.assertEqual(resumed.ingest_page(h[2:5], from_cursor="A", next_cursor="B")["added"], 1, "overlap: idempotent")
        self.assertEqual(resumed.ingest_page(h[4:], from_cursor="B", next_cursor="C")["added"], 2)
        self.assertEqual(resumed.ingest_page(h, from_cursor="C", next_cursor="D")["added"], 0, "full re-ingestion adds nothing")
        self.assertEqual(len(resumed.events()), 6)
        with self.assertRaisesRegex(EvidenceError, "another network"):
            shutil.copy(resumed.path, gev.source_path(self.tmp / "events", "0" * 64, self.GATE))
            gev.Ingestor(self.tmp / "events", network_sha256="0" * 64, gate_id=self.GATE, confirmed={})

    def test_inconsistent_duplicate_refused(self):
        ing = self.ingestor()
        ing.ingest_page(self.history(), from_cursor=None, next_cursor="A")
        dup = copy.deepcopy(self.history()[2])
        dup["valueJson"]["map"][2]["val"] = {"i128": "51"}
        with self.assertRaisesRegex(EvidenceError, "different content"):
            ing.ingest_page([dup], from_cursor="A", next_cursor="B")

    def test_every_acceptance_condition(self):
        base = self.history()[0]
        cases = {
            "not the expected Gate": dict(contractId=self.TOKEN),
            "type must be 'contract'": dict(type="diagnostic"),
            "successful contract call": dict(inSuccessfulContractCall=False),
            "no proven terminal SUCCESS": dict(txHash="ee" * 32),
            "differs from the confirmed inclusion ledger": dict(ledger=999),
            "missing original event id": dict(id=""),
            "another network": dict(network_passphrase_sha256="0" * 64),
        }
        mutations = {
            "unsupported event schema v=2": lambda e: e["valueJson"]["map"][0].update(val={"u32": 2}),
            "unexpected data key": lambda e: e["valueJson"]["map"].append({"key": {"symbol": "agent"}, "val": {"u32": 1}}),
            "data keys": lambda e: e["valueJson"]["map"].pop(),
            "topics must be": lambda e: e["topicJson"].append({"u32": 1}),
            "expected ScVal u32": lambda e: e["topicJson"].__setitem__(1, {"address": self.GATE}),
            "unexpected event": lambda e: e["topicJson"].__setitem__(0, {"symbol": "mandate_unknown"}),
        }
        bad = []
        for fragment, over in cases.items():
            bad.append((fragment, dict(copy.deepcopy(base), **over)))
        for fragment, mutate in mutations.items():
            e = copy.deepcopy(base)
            mutate(e)
            bad.append((fragment, e))
        for n, (fragment, e) in enumerate(bad):
            with self.assertRaisesRegex(EvidenceError, fragment):
                self.decode(e)
            ing = self.ingestor(self.tmp / f"ev{n}")
            res = ing.ingest_page([e], from_cursor=None, next_cursor="A")
            self.assertEqual((res["added"], res["rejected"]), (0, 1), fragment)
            self.assertIn(fragment, ing.rejections()[0]["reason"])

    def test_i128_json_forms(self):
        e = self.history()[2]
        e["valueJson"]["map"][2]["val"] = {"i128": {"hi": 0, "lo": 50}}
        ing = self.ingestor()
        ing.ingest_page([self.history()[0], e], from_cursor=None, next_cursor="A")
        self.assertEqual(ing.events()[1]["data"]["amount"], "50")

    def test_reconciliation_failures(self):
        ing = self.ingestor()
        ing.ingest_page(self.history(), from_cursor=None, next_cursor="A")
        events = ing.events()
        grants, states = self.views()
        checks = [
            (lambda: gev.reconcile(events, grants, {**states, 1: dict(states[1], seq=3)}), "without gaps"),
            (lambda: gev.reconcile(events, grants, {**states, 1: dict(states[1], spent="90")}), "State.spent"),
            (lambda: gev.reconcile(events, grants, {**states, 2: dict(states[2], revoked=False)}), "State.revoked"),
            (lambda: gev.reconcile(events, {1: {"expires": 1}, 2: grants[2]}, states), "Grant.expires"),
            (lambda: gev.reconcile(events, {1: grants[1]}, states), "view missing"),
            (lambda: gev.reconcile(events + [dict(events[0], event_id="0000000199-0001", ledger=199, ordinal=99)], grants, states),
             "exactly one expected"),
            (lambda: gev.reconcile(events, grants, states, [{"from_gate": True, "superseded": False, "identity": ["x"], "reason": "r"}]),
             "unresolved rejected Gate event"),
        ]
        late = dict(copy.deepcopy(events[-1]), event_id="0000000110-0001", ledger=110, id=2, ordinal=100)
        late["data"] = {"seq_after": 2, "amount": "1"}
        checks.append((lambda: gev.reconcile(events + [late], grants, {**states, 2: dict(states[2], seq=2, spent="51")}),
                       "execution after revocation"))
        for fn, fragment in checks:
            self.assertIn(fragment, "\n".join(fn()), fragment)

    def test_confirmed_transactions_come_from_fully_validated_proofs_only(self):
        plan, plan_sha = load_plan(INFRA / "deploy-plan.json")
        m = fx.fixture_manifest(plan)
        args = dict(plan_sha256=m["plan"]["sha256"], network_sha256=self.NET, run_id=m["run_id"],
                    manifest_sha256=gev.manifest_digest(m))
        confirmed = gev.confirmed_from_manifest(m, plan, **args)
        self.assertEqual(len(confirmed), 8, "4 uploads + 4 deploys proven")
        broken = copy.deepcopy(m)
        broken["steps"][next(i for i, s in enumerate(broken["steps"]) if s["id"] == "upload_executor")]["attempts_log"][0].pop("confirmation")
        with self.assertRaisesRegex(EvidenceError, "no event can be trusted"):
            gev.confirmed_from_manifest(broken, plan, **dict(args, manifest_sha256=gev.manifest_digest(broken)))
        for over, fragment in ((dict(manifest_sha256="0" * 64), "manifest digest"), (dict(run_id="other"), "run"),
                               (dict(network_sha256="1" * 64), "network"), (dict(plan_sha256="2" * 64), "plan")):
            with self.assertRaisesRegex(EvidenceError, fragment):
                gev.confirmed_from_manifest(m, plan, **dict(args, **over))


class Delivery(TempRepo):
    def setUp(self):
        super().setUp()
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")
        self.text = (INFRA / "public" / "feed.v1.json").read_text()
        self.dir = self.tmp / "delivery"

    def test_atomic_pointer_and_digest(self):
        p1 = ev.deliver_feed(self.text, self.dir)
        self.assertEqual(ev.check_delivery(self.dir, spec=self.spec), [])
        self.assertEqual(p1["sha256"], hashlib.sha256(self.text.encode()).hexdigest())
        self.assertEqual(ev.deliver_feed(self.text, self.dir), p1, "re-delivery of the same content is idempotent")
        fixture = (INFRA / "examples" / "feed.public.fixture.json").read_text()
        with self.assertRaisesRegex(EvidenceError, "fixture"):
            ev.deliver_feed(fixture, self.dir)  # R2: an invalid production feed is never delivered
        p2 = ev.deliver_feed(fixture, self.dir, allow_fixtures=True)
        self.assertTrue((self.dir / p1["feed"]).is_file(), "previous immutable file kept")
        self.assertNotEqual(p1["feed"], p2["feed"])
        self.assertIn("fixture", "\n".join(ev.check_delivery(self.dir, spec=self.spec)), "fixtures refused in production")
        self.assertEqual(ev.check_delivery(self.dir, spec=self.spec, allow_fixtures=True), [])
        self.assertFalse(list(self.dir.glob("*.tmp")) + list((self.dir / "feeds").glob("*.tmp"))
                         + list(self.dir.glob(".*")) + list((self.dir / "feeds").glob(".*")), "no temporary or hidden file served")

    def test_divergent_digest_and_pointer_escape_refused(self):
        p = ev.deliver_feed(self.text, self.dir)
        (self.dir / p["feed"]).write_text(self.text.replace('"empty"', '"real"', 1))
        self.assertIn("digest differs", "\n".join(ev.check_delivery(self.dir, spec=self.spec)))
        pointer = json.loads((self.dir / "current.json").read_text())
        pointer["feed"] = "../../etc/passwd"
        (self.dir / "current.json").write_text(json.dumps(pointer))
        self.assertIn("outside feeds/", "\n".join(ev.check_delivery(self.dir, spec=self.spec)))
        (self.dir / "current.json").unlink()
        self.assertIn("pointer", "\n".join(ev.check_delivery(self.dir, spec=self.spec)))

    def test_cli_publish_and_check_delivery(self):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        mt7 = str(SCRIPTS / "mt7")
        r = subprocess.run([mt7, "feed", "publish", "--out", str(self.tmp / "f.json"), "--deliver-dir", str(self.dir)],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(subprocess.run([mt7, "feed", "check-delivery", str(self.dir)], env=env).returncode, 0)
        (self.dir / "current.json").write_text("{}")
        self.assertEqual(subprocess.run([mt7, "feed", "check-delivery", str(self.dir)], env=env, capture_output=True).returncode, 9)


if __name__ == "__main__":
    unittest.main()


class CodexCPublicCompleteWithPresign(unittest.TestCase):
    """Codex C, TASK-009 R3 / TASK-010 (HIGH and MEDIUM): a complete public
    projection with a pre-signed order made the producer raise TypeError
    (evidence._summarise read the removed off-chain observation), and an
    `observed` pointing at a missing entry raised StopIteration."""

    def setUp(self):
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")
        self.tech = json.loads((INFRA / "examples" / "feed.complete.fixture.json").read_text())
        self.pub = json.loads((INFRA / "examples" / "feed.public.complete.fixture.json").read_text())

    def sc(self, feed, sid):
        return next(s for s in feed["scenarios"] if s["id"] == sid)

    def test_reproduction_no_longer_raises(self):
        projected = ev.public_projection(self.tech)  # raised TypeError before the fix
        self.assertEqual(projected, self.pub, "committed public fixture = projection of the technical one")
        self.assertEqual(ev.validate_feed(projected, allow_fixtures=True, spec=self.spec, public=True), [])

    def test_complete_c_and_d_are_on_chain_without_crediting_the_presign(self):
        for sid, presign_n, after_presign in (("C", 3, 5), ("D", 2, 4)):
            tech, pub = self.sc(self.tech, sid), self.sc(self.pub, sid)
            self.assertEqual((tech["status"], pub["status"]), ("on_chain", "on_chain"), sid)
            self.assertEqual(pub["coverage"]["executable_with_evidence"], 5)
            self.assertEqual((pub["coverage"]["offchain_steps"], pub["coverage"]["offchain_with_evidence"]), (1, 0))
            self.assertEqual(pub["expectation"], {"matched": 5, "mismatched": 0, "unevaluated": 1})
            pre = next(st for st in pub["steps"] if st["n"] == presign_n)
            self.assertEqual((pre["observed"], pre["evidence"]), (None, []), "pre-signature is not public")
            dep = next(st for st in pub["steps"] if st["n"] == after_presign)
            self.assertIsNone(dep["order_binding_verified"], "no proof attributed to the removed pre-signature")
            self.assertIsNone(dep["ordering_verified"])
            tech_pre = next(st for st in tech["steps"] if st["n"] == presign_n)
            self.assertEqual(tech_pre["observed"]["evidence_class"], "offchain_authorization")
            self.assertIsNone(tech_pre["evidence"][0]["tx_hash"], "preparation never carries a transaction")
            self.assertIsNone(tech_pre["evidence"][0]["submission_status"], "preparation is not a submission")
        d5 = next(st for st in self.sc(self.pub, "D")["steps"] if st["n"] == 5)
        self.assertTrue(d5["ordering_verified"], "D.5 after D.4: both confirmed, ordering demonstrable")

    def test_production_refusal_is_structured(self):
        for feed, public in ((self.tech, False), (self.pub, True)):
            problems = ev.validate_feed(feed, spec=self.spec, public=public)
            self.assertIsInstance(problems, list)
            self.assertIn("feed contains fixture evidence (refused unless explicitly allowed)", problems)

    def test_missing_reference_is_a_refusal_not_an_exception(self):
        feed = copy.deepcopy(self.tech)
        next(st for st in self.sc(feed, "C")["steps"] if st["n"] == 5)["observed"]["evidence_id"] = "FIXTURE-missing"
        problems = "\n".join(ev.validate_feed(feed, allow_fixtures=True, spec=self.spec))
        self.assertIn("references an evidence entry that does not exist", problems)

    def test_absent_evidence_never_becomes_confirmation(self):
        pub = copy.deepcopy(self.pub)
        st6 = next(st for st in self.sc(pub, "C")["steps"] if st["n"] == 6)
        st6["evidence"], st6["observed"] = [], None
        problems = "\n".join(ev.validate_feed(pub, allow_fixtures=True, spec=self.spec, public=True))
        self.assertIn("status is not derived", problems, "on_chain cannot survive a missing confirmation")
        regenerated = ev.public_projection(self.tech)
        self.assertEqual(self.sc(regenerated, "C")["status"], "on_chain")
        tech = copy.deepcopy(self.tech)
        st6 = next(st for st in self.sc(tech, "C")["steps"] if st["n"] == 6)
        st6["evidence"] = []
        st6["observed"] = None
        self.sc(tech, "C").update(ev._summarise(self.sc(tech, "C")["steps"]))
        tech["provenance_summary"] = ev._provenance_summary([e for s in tech["scenarios"] for x in s["steps"] for e in x["evidence"]])
        self.assertEqual(self.sc(ev.public_projection(tech), "C")["status"], "incomplete")

    def test_key_order_is_irrelevant(self):
        feed = copy.deepcopy(self.pub)
        cov = self.sc(feed, "C")["coverage"]
        self.sc(feed, "C")["coverage"] = dict(reversed(list(cov.items())))
        self.assertEqual(ev.validate_feed(feed, allow_fixtures=True, spec=self.spec, public=True), [])

    def test_no_schema_valid_mutation_crashes_the_validator(self):
        """Null out or retype every step field in turn: always a list, never an exception."""
        for sid in ("C", "D"):
            for i, step in enumerate(self.sc(self.pub, sid)["steps"]):
                for key in step:
                    for value in (None, [], {}, "x", 0):
                        feed = copy.deepcopy(self.pub)
                        self.sc(feed, sid)["steps"][i][key] = value
                        self.assertIsInstance(ev.validate_feed(feed, allow_fixtures=True, spec=self.spec, public=True), list)
