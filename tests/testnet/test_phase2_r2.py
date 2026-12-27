"""TASK-007 Phase 2 R2 (offline): N-01 namespace parity, F-03 event ingestion
consistency, deployment_status without proof, I-04 posture, C-01 delivery on
raw bytes (Codex B R1 final, Codex C TASK-009 R4 / TASK-010 R1)."""

import copy
import hashlib
import json
import os
import shutil
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

import fixtures_gen as fx
from _support import SCRIPTS, ZERO_ACCOUNT, TempRepo
import test_phase2_r1 as r1
import test_pipeline as tp
from test_phase2_r1 import gate_event
from test_pipeline import UPLOAD_TX, not_found

from mandate_testnet import durable
from mandate_testnet import events as gev
from mandate_testnet import evidence as ev
from mandate_testnet import manifest as mf
from mandate_testnet import scenarios as scn
from mandate_testnet import strkey
from mandate_testnet.config import TESTNET_PASSPHRASE
from mandate_testnet.errors import ConfigError, EvidenceError, ManifestError, ReconcileRequired
from mandate_testnet.pipeline import (
    Context,
    b_derive_contract_ids,
    load_plan,
    resolve_namespace,
)

from _support import INFRA

PLAN, PLAN_SHA = load_plan(INFRA / "deploy-plan.json")
ROLES = PLAN["deployment_order"]


class NamespaceParity(tp.PipelineCase):
    """N-01: predict, creation, manifest, id derivation and resume share ONE
    effective namespace; the four predicted ids equal the persisted ones."""

    def predict(self, run_id, namespace=None):
        argv = [str(SCRIPTS / "mt7"), "--state-dir", str(self.state), "deploy", "predict",
                "--run-id", run_id, "--deployer-address", ZERO_ACCOUNT]
        if namespace:
            argv += ["--salt-namespace", namespace]
        r = subprocess.run(argv, env={"PATH": os.environ["PATH"], "HOME": str(self.home)}, capture_output=True, text=True)
        return r.returncode, (json.loads(r.stdout) if r.returncode == 0 else r.stderr)

    def create(self, run_id, namespace=None):
        """Open a new run with the REAL plan (no execution) and derive its ids."""
        pipe = self.make(plan=PLAN, execute=False, run=run_id, environ={"HOME": str(self.home)})
        pipe.salt_namespace = namespace
        pipe._open(False, False)
        ctx = Context(pipe.cfg, pipe.manifest, pipe.run_dir, pipe.identities, pipe.plan)
        b_derive_contract_ids(pipe, {}, {"deployer_address": ZERO_ACCOUNT,
                                         "salts": {r: ctx.resolve("{salt:%s}" % r) for r in ROLES}})
        pipe.save()
        return pipe

    def persisted(self, run_id):
        m = self.manifest(run_id)
        return m["salt_namespace"], {r: m["contracts"][r]["expected_contract_id"] for r in ROLES}

    def predicted(self, out):
        return out["salt_namespace"], {r: out["contracts"][r]["contract_id"] for r in ROLES}

    def test_default_v2_predicted_equals_persisted(self):
        rc, before = self.predict("run-a")
        self.assertEqual((rc, before["namespace_source"]), (0, "plan_default"))
        self.create("run-a")
        rc, after = self.predict("run-a")
        self.assertEqual((rc, after["namespace_source"]), (0, "run_manifest"))
        ns, ids = self.persisted("run-a")
        self.assertEqual(ns, "v2", "never the hidden literal v1")
        self.assertEqual(self.predicted(before), (ns, ids))
        self.assertEqual(self.predicted(after), (ns, ids))
        for r in ROLES:
            label = after["contracts"][r]["label"]
            self.assertTrue(label.startswith("mandate:testnet:v2:"))
            self.assertEqual(ids[r], strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, mf.sha256_text(label)))

    def test_explicit_namespace_parity(self):
        rc, before = self.predict("run-c", "v2-scn-c")
        self.create("run-c", "v2-scn-c")
        rc2, after = self.predict("run-c")
        self.assertEqual((rc, rc2), (0, 0))
        self.assertEqual(self.predicted(before), self.persisted("run-c"))
        self.assertEqual(self.predicted(after), self.persisted("run-c"), "resume of predict uses the recorded namespace")

    def test_resume_keeps_recorded_and_refuses_silent_change(self):
        self.create("run-r", "v2-scn-b")
        again = self.make(plan=PLAN, execute=False, run="run-r", environ={"HOME": str(self.home)})
        again._open(True, False)
        self.assertEqual(again.manifest["salt_namespace"], "v2-scn-b", "no explicit value: the recorded one")
        changed = self.make(plan=PLAN, execute=False, run="run-r", environ={"HOME": str(self.home)})
        changed.salt_namespace = "v2"
        with self.assertRaisesRegex(ManifestError, "differs from the one that started this run"):
            changed._open(True, False)
        rc, err = self.predict("run-r", "v2")
        self.assertEqual(rc, 5, err)
        self.assertEqual(self.persisted("run-r")[0], "v2-scn-b")

    def test_historical_manifest_keeps_its_namespace(self):
        self.create("run-h", "v2-hist")
        m = self.manifest("run-h")
        m["salt_namespace"] = "v1"  # a manifest created before R2 (hidden v1 default)
        m.pop("contracts")
        mf.save(self.manifest_path("run-h"), m)
        old = self.make(plan=PLAN, execute=False, run="run-h", environ={"HOME": str(self.home)})
        old._open(True, False)
        self.assertEqual(old.manifest["salt_namespace"], "v1", "history is preserved, never rewritten")
        rc, out = self.predict("run-h")
        self.assertEqual((rc, out["salt_namespace"], out["namespace_source"]), (0, "v1", "run_manifest"))
        self.assertTrue(all(c["label"].startswith("mandate:testnet:v1:") for c in out["contracts"].values()))

    def test_new_runs_refuse_reserved_and_implicit(self):
        with self.assertRaisesRegex(ConfigError, "reserved"):
            self.create("run-v1", "v1")
        rc, err = self.predict("run-v1", "v1")
        self.assertEqual(rc, 2, err)
        no_default = json.loads(json.dumps(PLAN))
        del no_default["salt_scheme"]["default_namespace"]
        with self.assertRaisesRegex(ConfigError, "pass --salt-namespace explicitly"):
            resolve_namespace(no_default)
        self.assertEqual(resolve_namespace(no_default, "v2-x"), "v2-x")
        with self.assertRaisesRegex(ConfigError, "must look like"):
            resolve_namespace(PLAN, "V2 ")
        with self.assertRaisesRegex(ManifestError, "no valid salt namespace"):
            resolve_namespace(PLAN, None, None, existing_run=True)

    def test_independent_instances_per_scenario_and_repetition(self):
        self.create("run-1")
        with self.assertRaisesRegex(ManifestError, "already used by run"):
            self.create("run-2")
        rc, err = self.predict("run-2")
        self.assertEqual(rc, 5, "a prediction for a NEW run never reuses an occupied namespace")
        self.create("run-c1", "v2-scn-c")
        self.create("run-c2", "v2-scn-c-r2")
        sets = [set(self.persisted(r)[1].values()) for r in ("run-1", "run-c1", "run-c2")]
        self.assertEqual(len(set.union(*sets)), 12, "three runs, twelve distinct contract ids")
        rc1, a = self.predict("fresh-x", "v2-scn-d")
        rc2, b = self.predict("fresh-y", "v2-scn-d")
        self.assertEqual(self.predicted(a), self.predicted(b), "run_id alone never changes the salt")


class EventStoreF03(r1.GateEventsBase):
    """F-03 (Codex A) with the acceptance of Codex B R1 final §6."""

    def test_aborted_page_leaves_memory_and_disk_untouched(self):
        ing = self.ingestor()
        h = self.history()
        ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")
        before_disk, before_mem = ing.path.read_bytes(), copy.deepcopy(ing.state)
        same_tx = gate_event("mandate_executed", 1, {"seq_after": 1, "amount": 5}, tx=self.tx(1), ledger=101,
                             eid="0000000101-0002", contract=self.GATE)  # valid, new, accepted into the work copy
        dup = copy.deepcopy(h[0])
        dup["valueJson"]["map"][1]["val"] = {"u32": 1}  # same identity, other content
        with self.assertRaises(gev.EventConflict):
            ing.ingest_page([same_tx, dup], from_cursor="A", next_cursor="B")
        self.assertEqual((ing.path.read_bytes(), ing.state), (before_disk, before_mem), "page applied whole or not at all")
        self.assertEqual(ing.ingest_page([h[1]], from_cursor="A", next_cursor="B")["added"], 1, "R1 repro: no ghost insertion")
        self.assertEqual(len(ing.events()), 2)
        self.assertEqual(len(self.ingestor().events()), 2, "conflict then resume from the kept checkpoint")

    def test_opaque_cursors_stale_and_replayed_pages(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:2], from_cursor=None, next_cursor="zz-9")
        ing.ingest_page(h[2:4], from_cursor="zz-9", next_cursor="aa-1")  # 'smaller' string: never ordered
        self.assertEqual(ing.cursor, "aa-1")
        with self.assertRaisesRegex(EvidenceError, "does not continue from the stored cursor"):
            ing.ingest_page(h[:2], from_cursor=None, next_cursor="zz-9")  # stale page
        self.assertEqual(ing.cursor, "aa-1", "the cursor never moves backwards (R1 repro)")
        gen = ing.generation
        replay = ing.ingest_page(h[2:4], from_cursor="zz-9", next_cursor="aa-1")  # crash after commit, caller retries
        self.assertEqual((replay["replayed"], ing.generation), (True, gen))
        with self.assertRaisesRegex(EvidenceError, "generation"):
            ing.ingest_page(h[4:], from_cursor="aa-1", next_cursor="B", expected_generation=gen - 1)
        ing.ingest_page(h[4:], from_cursor="aa-1", next_cursor="B", expected_generation=gen)
        self.assertEqual(len(ing.events()), 6)

    def test_same_ledger_order_is_arrival_not_id_string(self):
        G = self.GATE
        tx = self.tx(1)
        a = gate_event("mandate_issued", 1, {"expires": 60000}, tx=tx, ledger=101, eid="zzz", contract=G)
        b = gate_event("mandate_executed", 1, {"seq_after": 1, "amount": 5}, tx=tx, ledger=101, eid="aaa", contract=G)
        ing = self.ingestor(confirmed={tx: 101})
        ing.ingest_page([a], from_cursor=None, next_cursor="p1")
        ing.ingest_page([b], from_cursor="p1", next_cursor="p2")  # transaction split between pages
        self.assertEqual([e["event_id"] for e in ing.events()], ["zzz", "aaa"])
        self.assertEqual(gev.reconcile(ing.events(), {1: {"expires": 60000}},
                                       {1: {"spent": "5", "seq": 1, "revoked": False, "last_corr": "1"}}), [])

    def test_inconsistent_pages_refused(self):
        h = self.history()
        ing = self.ingestor()
        with self.assertRaisesRegex(EvidenceError, "not ordered by ledger"):
            ing.ingest_page([h[2], h[0]], from_cursor=None, next_cursor="A")
        ing.ingest_page(h[2:3], from_cursor=None, next_cursor="A")
        with self.assertRaisesRegex(EvidenceError, "older than the committed history"):
            ing.ingest_page(h[:1], from_cursor="A", next_cursor="B")
        self.assertEqual(ing.cursor, "A")

    def test_rejections_are_persisted_deduplicated_and_do_not_block(self):
        h = self.history()
        bad = copy.deepcopy(h[1])
        bad["txHash"] = "ee" * 32  # not proven
        ing = self.ingestor()
        ing.ingest_page([h[0], bad], from_cursor=None, next_cursor="A")
        ing.ingest_page([bad, h[2]], from_cursor="A", next_cursor="B")
        rej = self.ingestor().rejections()
        self.assertEqual((len(rej), rej[0]["count"], rej[0]["from_gate"], rej[0]["from_cursor"], rej[0]["index"]),
                         (1, 2, True, None, 1), "persisted with reason and original position, deduplicated")
        self.assertIn("unresolved rejected Gate event", "\n".join(gev.reconcile(ing.events(), {}, {}, rej)))
        self.assertEqual(ing.cursor, "B", "a rejection never blocks progress")

    def test_storage_failure_and_interruptions(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:2], from_cursor=None, next_cursor="A")
        disk, mem = ing.path.read_bytes(), copy.deepcopy(ing.state)
        for where, exc in (("os.replace", OSError("disk full")), ("os.replace", KeyboardInterrupt()),
                           ("os.fsync", OSError("I/O error"))):
            with mock.patch(f"mandate_testnet.durable.{where}", side_effect=exc):
                with self.assertRaises(type(exc)):
                    ing.ingest_page(h[2:4], from_cursor="A", next_cursor="B")
            self.assertEqual((ing.path.read_bytes(), ing.state), (disk, mem), where)
            self.assertEqual([p.name for p in ing.path.parent.iterdir() if p.name.endswith(".tmp")], [])
        with mock.patch("mandate_testnet.durable.fsync_dir", side_effect=KeyboardInterrupt()):  # dies AFTER the rename
            with self.assertRaises(KeyboardInterrupt):
                ing.ingest_page(h[2:4], from_cursor="A", next_cursor="B")
        restored = self.ingestor()
        self.assertEqual((restored.cursor, len(restored.events())), ("B", 3), "new state durable, then resumed")
        self.assertTrue(restored.ingest_page(h[2:4], from_cursor="A", next_cursor="B")["replayed"])

    def test_restore_revalidates_every_event(self):
        h = self.history()
        self.ingestor().ingest_page(h, from_cursor=None, next_cursor="A")
        with self.assertRaisesRegex(EvidenceError, "no longer proven on restore"):
            self.ingestor(confirmed={})  # R1 repro: rows survived an empty proof map
        partial = dict(self.confirmed())
        partial[self.tx(3)] = 999
        with self.assertRaisesRegex(EvidenceError, "no longer proven"):
            self.ingestor(confirmed=partial)
        path = self.ingestor().path
        state = json.loads(path.read_text())
        state["events"][0]["data"]["expires"] = 1
        path.write_text(json.dumps(state))
        with self.assertRaisesRegex(EvidenceError, "digest mismatch"):
            self.ingestor()
        path.write_text(path.read_text()[:100])
        with self.assertRaisesRegex(EvidenceError, "unreadable"):
            self.ingestor()

    def test_two_networks_and_two_gates_interleaved(self):
        h = self.history()
        other_net = hashlib.sha256(b"Other Network ; 2026").hexdigest()
        other = [dict(copy.deepcopy(e), network_passphrase_sha256=other_net) for e in h]
        a = self.ingestor()
        b = gev.Ingestor(self.tmp / "events", network_sha256=other_net, gate_id=self.GATE, confirmed=self.confirmed())
        a.ingest_page(h[:3], from_cursor=None, next_cursor="A1")
        b.ingest_page(other[:2], from_cursor=None, next_cursor="B1")
        a.ingest_page(h[3:], from_cursor="A1", next_cursor="A2")
        b.ingest_page(other[2:], from_cursor="B1", next_cursor="B2")
        self.assertNotEqual(a.path, b.path)
        self.assertEqual((len(a.events()), len(b.events())), (6, 6))
        self.assertTrue(all(e["key"][0] == other_net for e in b.events()))
        res = a.ingest_page(other[:1], from_cursor="A2", next_cursor="A3")
        self.assertEqual(res["rejected"], 1, "an event of another network never enters this source")
        gate2 = fx.contract_ids(namespace="v2-fixture-other")["mandate_gate"]
        self.assertNotEqual(gate2, self.GATE)
        c = gev.Ingestor(self.tmp / "events", network_sha256=self.NET, gate_id=gate2, confirmed=self.confirmed())
        self.assertEqual(c.events(), [], "one store per (network, Gate)")

    def test_single_writer(self):
        ing = self.ingestor()
        with durable.exclusive_writer(ing.lock_path):
            with self.assertRaises(durable.ConcurrentWriter):
                ing.ingest_page(self.history()[:1], from_cursor=None, next_cursor="A")
        self.assertEqual(ing.cursor, None)
        self.assertFalse(ing.path.exists())

    def test_operational_entry_requires_full_validation(self):
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        m = fx.fixture_manifest(plan)
        args = dict(plan=plan, plan_sha256=m["plan"]["sha256"], network_sha256=self.NET, run_id=m["run_id"],
                    manifest_sha256=gev.manifest_digest(m))
        ing = gev.Ingestor.from_manifest(self.tmp / "op", m, **args)
        self.assertEqual(ing.gate_id, m["contracts"]["mandate_gate"]["contract_id"])
        with self.assertRaisesRegex(EvidenceError, "manifest digest"):
            gev.Ingestor.from_manifest(self.tmp / "op", m, **dict(args, manifest_sha256="0" * 64))


class DurableWrites(TempRepo):
    def test_temporary_is_unique_and_never_followed(self):
        target = self.tmp / "state.json"
        outside = self.tmp / "outside.txt"
        outside.write_bytes(b"untouched")
        for planted in (target.with_name(target.name + ".tmp"), target.with_name("." + target.name + ".tmp")):
            planted.symlink_to(outside)  # a predictable temporary name would be written through
        durable.atomic_write_bytes(target, b"new")
        self.assertEqual((target.read_bytes(), outside.read_bytes()), (b"new", b"untouched"))
        self.assertFalse(target.is_symlink())

    def test_lock_conflicts_between_handles(self):
        lock = self.tmp / "x.lock"
        with durable.exclusive_writer(lock):
            with self.assertRaises(durable.ConcurrentWriter):
                with durable.exclusive_writer(lock):
                    pass
        with durable.exclusive_writer(lock):
            pass  # released after use


class DeploymentStatusNeedsProof(unittest.TestCase):
    def test_unproven_writes_never_verified(self):
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        m = fx.fixture_manifest(plan)
        self.assertEqual(ev.deployment_status(m, plan), "verified")
        bad = copy.deepcopy(m)
        for s in bad["steps"]:
            if s["network"] == "write" and s["status"] == "succeeded":
                s["outputs"].pop("tx_hash", None)
                s["attempts_log"][-1].pop("confirmation", None)
        with self.assertRaisesRegex(EvidenceError, "deployment status refused"):
            ev.deployment_status(bad, plan)  # Codex B repro: 40 strict problems, previously "verified"


class UnknownOutcomeI04(tp.PipelineCase):
    def test_new_run_refused_while_another_has_unknown_writes(self):
        self.responses[UPLOAD_TX] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.make().run()
        conf = mf.step(self.manifest(), "upload_gate")["attempts_log"][-1]["confirmation"]
        self.assertEqual((conf["status"], conf["record"]["request"]["params"]["hash"]), ("NOT_FOUND", UPLOAD_TX),
                         "the NOT_FOUND query stays bound to the hash")
        with self.assertRaisesRegex(ManifestError, "Abandoning a run does not undo them"):
            self.make(run="r2").run()
        self.assertFalse(self.manifest_path("r2").exists())
        stray = self.make(run="r3")
        stray.acknowledge_unknown = ["r1", "nope"]
        with self.assertRaisesRegex(ConfigError, "without unknown writes"):
            stray.run()
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True, retry_failed=True)
        self.assertEqual(self.cmds().count("contract upload"), 1,
                         "never re-sent while uncertain, even with --retry-failed")


def _category_fragments():
    return {"size": "size differs", "digest": "digest differs", "utf8_json": "not valid UTF-8 JSON",
            "metadata": "differs from the feed", "pointer": "pointer", "path": "feeds/", "missing": "missing",
            "fixture": "fixture", "public_validation": ""}


class DeliveryC01(TempRepo):
    def setUp(self):
        super().setUp()
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")
        self.raw = (INFRA / "public" / "feed.v1.json").read_bytes()
        self.dir = self.tmp / "public" / "testnet"

    def problems(self, **kw):
        return "\n".join(ev.check_delivery(self.dir, spec=self.spec, **kw))

    def test_shared_vectors_reach_the_documented_verdicts(self):
        root = INFRA / "examples" / "delivery"
        committed = {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
        self.assertEqual(committed, fx.delivery_rendered(), "run: python3 tests/testnet/fixtures_gen.py --write")
        cases = json.loads((root / "cases.json").read_text())["cases"]
        self.assertEqual(len(cases), 22)
        for c in cases:
            for allow, key in ((False, "production"), (True, "with_fixtures")):
                problems = ev.check_delivery(root / c["case"], spec=self.spec, allow_fixtures=allow)
                self.assertEqual("accept" if not problems else "refuse", c[key], (c["case"], key, problems[:2]))
                if problems and c["category"] and not allow:
                    self.assertIn(_category_fragments()[c["category"]], problems[0], (c["case"], problems[0]))
        crlf = next(root.glob("crlf/feeds/*.json")).read_bytes()
        self.assertIn(b"\r\n", crlf, "CRLF bytes preserved on disk")

    def test_crlf_and_truncation_on_raw_bytes(self):
        p = ev.deliver_feed(self.raw, self.dir)
        target = self.dir / p["feed"]
        target.write_bytes(self.raw.replace(b"\n", b"\r\n"))  # Codex B/C repro: 28 592 -> 29 662 bytes
        self.assertIn("size differs", self.problems())
        self.assertIn("digest differs", self.problems())
        target.write_bytes(self.raw[:-10])
        self.assertIn("size differs", self.problems())

    def test_each_metadata_field_checked_alone(self):
        for key, value in (("generated_at", "2026-01-01T00:00:00Z"), ("feed_kind", "real"), ("projection", "technical")):
            ev.deliver_feed(self.raw, self.dir)
            pointer = json.loads((self.dir / "current.json").read_bytes())
            pointer[key] = value
            (self.dir / "current.json").write_bytes(json.dumps(pointer).encode())
            self.assertIn(f"pointer {key} differs from the feed", self.problems(), key)

    def test_existing_file_compared_on_bytes_and_invalid_feeds_never_delivered(self):
        p = ev.deliver_feed(self.raw, self.dir)
        (self.dir / p["feed"]).write_bytes(self.raw.replace(b"\n", b"\r\n"))
        with self.assertRaisesRegex(EvidenceError, "different bytes"):
            ev.deliver_feed(self.raw, self.dir)
        with self.assertRaisesRegex(EvidenceError, "not valid UTF-8 JSON"):
            ev.deliver_feed(b"\xef\xbb\xbf" + self.raw, self.tmp / "other")
        technical = (INFRA / "examples" / "feed.empty.json").read_bytes()
        with self.assertRaisesRegex(EvidenceError, "invalid public feed"):
            ev.deliver_feed(technical, self.tmp / "other")
        self.assertFalse((self.tmp / "other" / "current.json").exists())

    def test_interrupted_writes_keep_the_previous_pointer(self):
        p1 = ev.deliver_feed(self.raw, self.dir)
        fixture = (INFRA / "examples" / "feed.public.complete.fixture.json").read_bytes()
        real_replace = os.replace

        def fail_on_pointer(src, dst):
            if str(dst).endswith("current.json"):
                raise KeyboardInterrupt
            return real_replace(src, dst)

        with mock.patch("mandate_testnet.durable.os.replace", side_effect=fail_on_pointer):
            with self.assertRaises(KeyboardInterrupt):
                ev.deliver_feed(fixture, self.dir, allow_fixtures=True)
        self.assertEqual(json.loads((self.dir / "current.json").read_bytes()), p1, "previous pointer intact")
        self.assertEqual(self.problems(), "")
        with mock.patch("mandate_testnet.durable.os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                ev.deliver_feed(fixture, self.tmp / "fresh", allow_fixtures=True)
        self.assertFalse(list((self.tmp / "fresh" / "feeds").iterdir()), "no partial content file")
        served = [str(x.relative_to(self.dir)) for x in self.dir.rglob("*")]
        self.assertFalse([x for x in served if x.endswith(".tmp") or "/." in "/" + x], served)

    def test_single_writer_and_concurrent_readers(self):
        fixture = (INFRA / "examples" / "feed.public.complete.fixture.json").read_bytes()
        ev.deliver_feed(self.raw, self.dir)
        with durable.exclusive_writer(ev._lock_for(self.dir)):
            with self.assertRaises(durable.ConcurrentWriter):
                ev.deliver_feed(fixture, self.dir, allow_fixtures=True)
        verdicts, stop = [], threading.Event()

        def reader():
            while not stop.is_set():
                verdicts.append(ev.check_delivery(self.dir, allow_fixtures=True))

        t = threading.Thread(target=reader)
        t.start()
        try:
            for i in range(30):
                ev.deliver_feed(fixture if i % 2 else self.raw, self.dir, allow_fixtures=True)
        finally:
            stop.set()
            t.join()
        self.assertTrue(verdicts)
        self.assertEqual([v for v in verdicts if v], [], "a reader never sees a mixed or partial delivery")

    def test_cli_publish_writes_exact_bytes_and_sidecar(self):
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home)}
        out = self.tmp / "f.json"
        r = subprocess.run([str(SCRIPTS / "mt7"), "feed", "publish", "--out", str(out), "--deliver-dir", str(self.dir)],
                           env=env, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        digest = hashlib.sha256(out.read_bytes()).hexdigest()
        self.assertEqual(Path(str(out) + ".sha256").read_text().split()[0], digest)
        self.assertEqual(json.loads((self.dir / "current.json").read_bytes())["sha256"], digest)
        out.write_bytes(out.read_bytes().replace(b"\n", b"\r\n"))
        r = subprocess.run([str(SCRIPTS / "mt7"), "feed", "validate", "--public", "--digest", str(out)], env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 9, "the sidecar is checked on raw bytes too")


if __name__ == "__main__":
    unittest.main()
