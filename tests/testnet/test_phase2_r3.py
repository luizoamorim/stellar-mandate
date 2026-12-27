"""TASK-007 Phase 2 R3 (offline): F-03-R2 (Codex B R2 commit review §4) and the
I-04 limit of interrupted `running` writes (§5)."""

import copy
import json
import os
import unittest
from unittest import mock

import test_phase2_r1 as r1
import test_pipeline as tp
from test_pipeline import UPLOAD_TX, not_found

from mandate_testnet import durable
from mandate_testnet import events as gev
from mandate_testnet import manifest as mf
from mandate_testnet.errors import ConfigError, EvidenceError, ManifestError, ReconcileRequired
from mandate_testnet.pipeline import run_active, uncertain_runs, unknown_runs


class StaleBaseF03R2(r1.GateEventsBase):
    """The checkpoint update verifies, under the writer lock, the base actually persisted."""

    def bad(self):
        e = copy.deepcopy(self.history()[2])
        e["txHash"] = "ee" * 32  # not proven: rejected, recorded
        return e

    def disk(self):
        c = self.ingestor()
        return c.cursor, c.generation, [e["event_id"] for e in c.events()], c.rejections()

    def test_control_a_two_instances_stale_update_refused(self):
        h = self.history()
        a, b = self.ingestor(), self.ingestor()  # both created before the first page
        a.ingest_page(h[:1], from_cursor=None, next_cursor="A", expected_generation=0)
        a.ingest_page([h[1], self.bad()], from_cursor="A", next_cursor="B", expected_generation=1)
        persisted, raw = self.disk(), a.path.read_bytes()
        self.assertEqual(persisted[:3], ("B", 2, ["0000000101-0001", "0000000102-0001"]))
        self.assertEqual(len(persisted[3]), 1)
        with self.assertRaisesRegex(gev.StaleCheckpoint, "a checkpoint was created by another writer"):
            b.ingest_page(h[:1], from_cursor=None, next_cursor="A", expected_generation=0)  # Codex B control A
        self.assertEqual(a.path.read_bytes(), raw, "nothing written by the stale instance")
        self.assertEqual(self.disk(), persisted, "both events, cursor B, generation 2 and the rejection survive")
        for use in (lambda: b.cursor, lambda: b.events(),
                    lambda: b.ingest_page(h[2:3], from_cursor="B", next_cursor="C")):
            with self.assertRaisesRegex(gev.StaleCheckpoint, "reload"):
                use()  # invalidated: no stale memory can be reused, even for a valid continuation
        b.reload()
        self.assertEqual((b.cursor, b.generation, len(b.events()), len(b.rejections())), ("B", 2, 2, 1))
        with self.assertRaisesRegex(EvidenceError, "does not continue from the stored cursor"):
            b.ingest_page(h[:1], from_cursor=None, next_cursor="A")
        self.assertTrue(b.ingest_page([h[1], self.bad()], from_cursor="A", next_cursor="B")["replayed"], "idempotent")
        self.assertEqual(b.ingest_page([self.bad(), h[2]], from_cursor="B", next_cursor="C")["added"], 1)
        with self.assertRaisesRegex(gev.StaleCheckpoint, "persisted generation differs"):
            a.ingest_page(h[3:5], from_cursor="B", next_cursor="C2")  # now `a` is the stale one
        a.reload()
        a.ingest_page(h[3:], from_cursor="C", next_cursor="D", expected_generation=3)
        cur, gen, ids, rej = self.disk()
        self.assertEqual((cur, gen, len(ids)), ("D", 4, 6), "continuity after recovery")
        self.assertEqual((len(rej), rej[0]["count"]), (1, 2), "rejections preserved and still deduplicated")

    def test_control_b_failure_after_replacement_invalidates(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")
        with mock.patch("mandate_testnet.durable.fsync_dir", side_effect=OSError("EIO on directory fsync")):
            with self.assertRaises(OSError):
                ing.ingest_page([h[1], self.bad()], from_cursor="A", next_cursor="B")
        persisted = self.disk()
        self.assertEqual(persisted[:3], ("B", 2, ["0000000101-0001", "0000000102-0001"]), "the new state reached disk")
        with self.assertRaisesRegex(gev.StaleCheckpoint, "storage failed after the checkpoint was replaced"):
            ing.ingest_page([], from_cursor="A", next_cursor="C", expected_generation=1)  # Codex B control B
        with self.assertRaisesRegex(gev.StaleCheckpoint, "reload"):
            ing.generation
        self.assertEqual(self.disk(), persisted, "event 2, cursor B, generation 2 and the rejection kept")
        ing.reload()
        self.assertEqual((ing.cursor, ing.generation), ("B", 2))
        self.assertTrue(ing.ingest_page([h[1], self.bad()], from_cursor="A", next_cursor="B")["replayed"],
                        "the caller's retry of the page is idempotent")
        ing.ingest_page(h[2:], from_cursor="B", next_cursor="C", expected_generation=2)
        self.assertEqual(self.disk()[:3], ("C", 3, [e["event_id"] for e in ing.events()]))
        self.assertEqual(len(ing.events()), 6)

    def test_failure_before_replacement_keeps_the_instance_usable(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")
        for target in ("os.replace", "os.fsync"):
            with mock.patch(f"mandate_testnet.durable.{target}", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    ing.ingest_page(h[1:2], from_cursor="A", next_cursor="B")
            self.assertEqual((ing.cursor, ing.generation), ("A", 1), "disk unchanged, so memory is still its base")
        self.assertEqual(ing.ingest_page(h[1:2], from_cursor="A", next_cursor="B")["added"], 1)
        self.assertEqual(self.disk()[:2], ("B", 2))

    def test_disappeared_replaced_or_rolled_back_checkpoint_refused(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")
        backup = ing.path.read_bytes()
        ing.ingest_page(h[1:2], from_cursor="A", next_cursor="B")
        current = ing.path.read_bytes()
        ing.path.unlink()
        with self.assertRaisesRegex(gev.StaleCheckpoint, "disappeared"):
            ing.ingest_page(h[2:3], from_cursor="B", next_cursor="C")
        self.assertFalse(ing.path.exists(), "never recreated from memory")
        ing.path.write_bytes(backup)  # an older, internally valid checkpoint restored over the newer one
        with self.assertRaises(gev.StaleCheckpoint):
            ing.ingest_page(h[2:3], from_cursor="B", next_cursor="C")
        ing.reload()
        self.assertEqual((ing.cursor, ing.generation), ("A", 1), "reload adopts what is persisted, explicitly")
        ing.path.write_bytes(current)
        other = self.ingestor()
        state = json.loads(current)
        state["history_note"] = "x"
        ing.path.write_bytes(json.dumps(state).encode())  # same fields, other bytes
        with self.assertRaisesRegex(gev.StaleCheckpoint, "state digest|changed"):
            other.ingest_page(h[2:3], from_cursor="B", next_cursor="C")
        with self.assertRaisesRegex(EvidenceError, "digest mismatch"):
            other.reload()  # reload revalidates everything; a failed reload keeps the instance invalid
        with self.assertRaisesRegex(gev.StaleCheckpoint, "reload"):
            other.cursor

    def test_memory_tampering_detected_under_the_lock(self):
        h = self.history()
        ing = self.ingestor()
        ing.ingest_page(h[:2], from_cursor=None, next_cursor="A")
        ing.state["cursor"] = "Z"
        with self.assertRaisesRegex(gev.StaleCheckpoint, "persisted cursor differs"):
            ing.ingest_page(h[2:3], from_cursor="Z", next_cursor="B")
        ing.reload()
        ing.state["events"].pop()
        with self.assertRaisesRegex(gev.StaleCheckpoint, "persisted state digest differs"):
            ing.ingest_page(h[2:3], from_cursor="A", next_cursor="B")
        ing.reload()
        self.assertEqual(len(ing.events()), 2)

    def test_check_and_write_happen_under_one_lock(self):
        h = self.history()
        ing = self.ingestor()
        seen = []
        real = gev.Ingestor._verify_base

        def spy(inst):
            with self.assertRaises(durable.ConcurrentWriter):
                with durable.exclusive_writer(inst.lock_path):
                    pass
            seen.append("locked")
            return real(inst)

        with mock.patch.object(gev.Ingestor, "_verify_base", spy):
            ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")
            self.assertTrue(ing.ingest_page(h[:1], from_cursor=None, next_cursor="A")["replayed"])
        self.assertEqual(seen, ["locked", "locked"], "replay is also decided on the verified base")


class OrphanRunningI04(tp.PipelineCase):
    """I-04 limit (Codex B R2 §5): an interrupted `running` write of a dead run is
    uncertain; a live run lock means a write in flight; resume re-evaluates."""

    def leave_running(self, run="r1", step="upload_gate"):
        path = self.manifest_path(run)
        m = json.loads(path.read_text())
        for s in m["steps"]:
            if s["id"] == step:
                s["status"] = "running"
        path.write_text(json.dumps(m))

    def first_run_unknown(self, run="r1"):
        self.responses[UPLOAD_TX] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.make(run=run).run()
        self.responses.pop(UPLOAD_TX)

    def test_orphaned_running_write_counts_as_unknown(self):
        self.first_run_unknown()
        self.leave_running()  # the process died mid-write: never relabelled
        offline = next(s["id"] for s in self.manifest()["steps"] if s.get("network") != "write")
        self.leave_running(step=offline)  # an interrupted offline/read step is safe to repeat: not uncertain
        self.assertEqual(uncertain_runs(self.state, None)["r1"]["interrupted"], ["upload_gate"])
        self.assertEqual(unknown_runs(self.state, None), {"r1": ["upload_gate"]})
        with self.assertRaisesRegex(ManifestError, r"upload_gate interrupted.*Abandoning a run does not undo"):
            self.make(run="r2").run()
        self.assertFalse(self.manifest_path("r2").exists())
        second = self.make(run="r2")
        second.acknowledge_unknown = ["r1"]
        with self.assertRaises(ReconcileRequired):
            second.run()
        ack = self.manifest("r2")["acknowledged_unknown"]
        self.assertEqual((ack[0]["run_id"], ack[0]["steps"]), ("r1", ["upload_gate"]))
        self.assertEqual(self.statuses("r1")["upload_gate"], "running", "acknowledging does not resolve the old write")

    def test_live_run_lock_is_a_write_in_flight(self):
        self.first_run_unknown()
        self.leave_running()
        (self.state / "runs" / "r1" / ".lock").write_text(str(os.getpid()))  # held by a live process
        self.assertEqual(run_active(self.state / "runs" / "r1"), os.getpid())
        self.assertEqual(uncertain_runs(self.state, None)["r1"]["in_progress"], ["upload_gate"])
        second = self.make(run="r2")
        second.acknowledge_unknown = ["r1"]
        with self.assertRaisesRegex(ManifestError, "writing right now"):
            second.run()
        (self.state / "runs" / "r1" / ".lock").write_text("999999999")  # dead pid: orphaned again
        self.assertIsNone(run_active(self.state / "runs" / "r1"))
        self.assertEqual(uncertain_runs(self.state, None)["r1"]["interrupted"], ["upload_gate"])

    def test_resume_re_evaluates_other_runs(self):
        self.make().run()  # r1 completes: no uncertainty anywhere
        self.first_run_unknown(run="r2")  # r2 created afterwards, ends unknown
        with self.assertRaisesRegex(ManifestError, "Abandoning a run does not undo"):
            self.make().run(resume=True)
        again = self.make()
        again.acknowledge_unknown = ["r2"]
        again.run(resume=True)
        m = self.manifest()
        self.assertEqual([(a["run_id"], a["steps"]) for a in m["acknowledged_unknown"]], [("r2", ["upload_gate"])])
        self.assertIn("acknowledged_unknown", [e["event"] for e in m["history"]])
        self.make().run(resume=True)  # already acknowledged by this run: no new acknowledgement needed
        stray = self.make()
        stray.acknowledge_unknown = ["r2"]
        with self.assertRaisesRegex(ConfigError, "without unknown writes"):
            stray.run(resume=True)
        pending = [s["id"] for s in self.manifest("r2")["steps"] if s["status"] == "pending" and s.get("network") == "write"]
        self.leave_running(run="r2", step=pending[0])  # a NEW uncertain write appears in r2
        with self.assertRaisesRegex(ManifestError, f"{pending[0]} interrupted"):
            self.make().run(resume=True)
        self.assertEqual(len(self.manifest()["acknowledged_unknown"]), 1)

    def test_cli_resume_accepts_the_acknowledgement(self):
        from mandate_testnet import cli
        for sub in ("run", "resume"):
            args = cli.build_parser().parse_args(["deploy", sub, "--run-id", "r1", "--acknowledge-unknown", "r2",
                                                  "--acknowledge-unknown", "r3"])
            self.assertEqual(args.acknowledge_unknown, ["r2", "r3"], sub)
        self.assertIs(args.fn, cli.cmd_deploy_resume)

if __name__ == "__main__":
    unittest.main()
