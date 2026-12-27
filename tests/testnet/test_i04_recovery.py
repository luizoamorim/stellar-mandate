"""TASK-007 I-04 recovery (offline): an acknowledgement of an uncertain write is
bound to ONE attempt (run, step, attempt, start, printed hash) and never covers
a later attempt of the same step (Codex B R3 final §3, post-commit §4).
Also: the durable submission boundary, re-evaluation before every write and
explicit abandonment."""

import json
import os
import subprocess
import unittest
from unittest import mock

import test_pipeline as tp
from _support import GIT, SCRIPTS, ZERO_ACCOUNT
from test_pipeline import UPLOAD_TX, failed, not_found

from mandate_testnet import manifest as mf
from mandate_testnet import pipeline as pl
from mandate_testnet import schemas, strkey
from mandate_testnet.config import TESTNET_PASSPHRASE
from mandate_testnet.errors import ConfigError, ManifestError, NetworkWriteRefused, ReconcileRequired
from mandate_testnet.jsonschema_lite import validate as schema_validate
from mandate_testnet.pipeline import abandon, namespace_runs, uncertain_runs

RETRY_TX = "ee" * 32
OTHER_TX = "aa" * 32


def gate_id(run):
    return strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, mf.sha256_text(f"mt7|{run}|gate"))


class I04Case(tp.PipelineCase):
    def beh(self, run, upload_tx=UPLOAD_TX):
        return dict(self.behavior, contract_id=gate_id(run),
                    tx_hashes={"contract upload": upload_tx, "contract deploy": tp.TX})

    def pipe(self, run, ack=(), upload_tx=UPLOAD_TX, **kw):
        p = self.make(run=run, behavior=self.beh(run, upload_tx), **kw)
        p.acknowledge_unknown = list(ack)
        return p

    def r1_unknown(self, upload_tx=UPLOAD_TX):
        """r1: the upload printed its hash, getTransaction kept answering NOT_FOUND."""
        self.responses[upload_tx] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.pipe("r1", upload_tx=upload_tx).run()
        self.responses.pop(upload_tx)
        self.assertEqual(self.statuses("r1")["upload_gate"], "unknown")

    def edit(self, run, fn):
        path = self.manifest_path(run)
        m = json.loads(path.read_text())
        fn(m)
        path.write_text(json.dumps(m))

    def add_interrupted_attempt(self, run="r1", step="upload_gate", tx_hash=None, started_at="2026-12-27T10:00:00Z"):
        """Represent a NEW attempt of the same step, interrupted after the spawn."""
        def fn(m):
            s = mf.step(m, step)
            s["attempts"] += 1
            s["status"] = "running"
            s["attempts_log"].append({"attempt": s["attempts"], "started_at": started_at or s["attempts_log"][-1]["started_at"],
                                      "finished_at": None, "status": "running", "returncode": None,
                                      "tx_hash": tx_hash, "submission": "started"})
        self.edit(run, fn)

    def acks(self, run="r2"):
        return [(a["run_id"], a["steps"], [(i["attempt"], i["tx_hash"], i["condition"]) for i in a.get("attempts", [])])
                for a in self.manifest(run).get("acknowledged_unknown", [])]

    def uploads(self):
        return self.cmds().count("contract upload")


class AttemptBoundAcknowledgement(I04Case):
    def test_codex_b_control_second_attempt_is_not_inherited(self):
        """Codex B R3 §3: after acknowledging upload attempt 1, an interrupted
        attempt 2 of the SAME step was covered by the (run, step) record."""
        self.r1_unknown()
        self.pipe("r2", ack=["r1"]).run()  # r2 proceeds despite r1 attempt 1, and completes
        self.assertEqual(self.acks(), [("r1", ["upload_gate"], [(1, UPLOAD_TX, "unknown")])])
        self.add_interrupted_attempt()
        guard = self.pipe("r2")
        guard.manifest = self.manifest("r2")
        with self.assertRaisesRegex(ManifestError, r"upload_gate interrupted \[attempt 2, no hash; token r1/upload_gate#2@none\]"):
            guard._other_runs_guard(guard.manifest["acknowledged_unknown"])  # previously returned []
        with self.assertRaisesRegex(ManifestError, r"attempt 2.*Abandoning a run does not undo"):
            self.pipe("r2").run(resume=True)
        with self.assertRaisesRegex(ManifestError, r"needs the attempt-specific token.*r1/upload_gate#2@none"):
            self.pipe("r2", ack=["r1"]).run(resume=True)  # repeating the bare run id is not enough
        with self.assertRaisesRegex(ConfigError, "names no unacknowledged uncertain attempt: r1/upload_gate#1"):
            self.pipe("r2", ack=["r1/upload_gate#2@none", "r1/upload_gate#1@" + UPLOAD_TX]).run(resume=True)
        self.pipe("r2", ack=["r1/upload_gate#2@none"]).run(resume=True)
        self.assertEqual(self.acks(), [("r1", ["upload_gate"], [(1, UPLOAD_TX, "unknown")]),
                                       ("r1", ["upload_gate"], [(2, None, "interrupted")])])
        events = [e for e in self.manifest("r2")["history"] if e["event"] == "acknowledged_unknown"]
        self.assertEqual([e["attempts"] for e in events],
                         [["r1/upload_gate#1@" + UPLOAD_TX], ["r1/upload_gate#2@none"]])
        self.assertEqual(self.statuses("r1")["upload_gate"], "running", "acknowledging resolves nothing in r1")
        self.pipe("r2").run(resume=True)  # both attempts held: nothing new to acknowledge

    def test_real_retry_creates_an_attempt_that_needs_its_own_acknowledgement(self):
        self.r1_unknown()
        self.pipe("r2", ack=["r1"]).run()
        self.reconcile("upload_gate", "failed_onchain", {}, response=failed(UPLOAD_TX, 80))  # r1 attempt 1 is terminal
        self.pipe("r3").run()  # no uncertainty left anywhere: no acknowledgement needed
        self.responses[RETRY_TX] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.pipe("r1", upload_tx=RETRY_TX).run(resume=True, retry_failed=True)  # explicit retry: attempt 2
        self.assertEqual(self.uploads(), 4, "r1 #1, r2, r3, r1 #2: nothing re-sent automatically")
        with self.assertRaisesRegex(ManifestError, "token r1/upload_gate#2@" + RETRY_TX):
            self.pipe("r2").run(resume=True)
        with self.assertRaisesRegex(ManifestError, "needs the attempt-specific token"):
            self.pipe("r2", ack=["r1"]).run(resume=True)
        with self.assertRaisesRegex(ConfigError, "names no unacknowledged"):
            self.pipe("r2", ack=["r1/upload_gate#2@" + OTHER_TX]).run(resume=True)  # wrong hash
        self.pipe("r3", ack=["r1"]).run(resume=True)  # r3 never acknowledged upload_gate of r1: bare id is enough
        self.pipe("r2", ack=["r1/upload_gate#2@" + RETRY_TX]).run(resume=True)
        self.assertEqual(self.acks()[-1], ("r1", ["upload_gate"], [(2, RETRY_TX, "unknown")]))
        self.assertEqual(self.acks("r3"), [("r1", ["upload_gate"], [(2, RETRY_TX, "unknown")])])

    def test_hash_and_start_time_are_part_of_the_binding(self):
        self.r1_unknown()
        self.pipe("r2", ack=["r1"]).run()
        last = lambda m: mf.step(m, "upload_gate")["attempts_log"][-1]  # noqa: E731
        self.edit("r1", lambda m: last(m).update(tx_hash=OTHER_TX))  # same attempt number, other hash
        with self.assertRaisesRegex(ManifestError, "token r1/upload_gate#1@" + OTHER_TX):
            self.pipe("r2").run(resume=True)
        self.edit("r1", lambda m: last(m).update(tx_hash=UPLOAD_TX, started_at="2026-01-01T00:00:00Z"))
        with self.assertRaisesRegex(ManifestError, "UNKNOWN outcome"):
            self.pipe("r2").run(resume=True)

    def test_attempt_number_alone_distinguishes_attempts(self):
        """Start times have one-second resolution: two attempts without a printed
        hash, started in the same second, are still two attempts."""
        p = self.pipe("r1")
        real = p.cli.run

        def run(args, **kw):
            if " ".join(args[:2]) == "contract upload":
                raise KeyboardInterrupt  # after the spawn, before any hash
            return real(args, **kw)

        p.cli.run = run
        with self.assertRaises(KeyboardInterrupt):
            p.run()
        self.pipe("r2", ack=["r1"]).run()
        self.assertEqual(self.acks(), [("r1", ["upload_gate"], [(1, None, "interrupted")])])
        self.edit("r1", lambda m: mf.step(m, "upload_gate")["attempts_log"][-1].update(status="interrupted"))
        self.add_interrupted_attempt(started_at=None)  # same start, same (absent) hash, attempt 2
        a1, a2 = mf.step(self.manifest("r1"), "upload_gate")["attempts_log"]
        self.assertEqual((a1["started_at"], a1["tx_hash"]), (a2["started_at"], a2["tx_hash"]))
        with self.assertRaisesRegex(ManifestError, "needs the attempt-specific token.*r1/upload_gate#2@none"):
            self.pipe("r2", ack=["r1"]).run(resume=True)
        with self.assertRaisesRegex(ConfigError, "names no unacknowledged"):
            self.pipe("r2", ack=["r1/upload_gate#1@none"]).run(resume=True)
        self.pipe("r2", ack=["r1/upload_gate#2@none"]).run(resume=True)

    def test_legacy_run_step_acknowledgement_covers_nothing(self):
        self.r1_unknown()
        self.pipe("r2", ack=["r1"]).run()
        legacy = {"run_id": "r1", "steps": ["upload_gate"], "at": "2026-12-26T00:00:00Z", "note": pl.ACK_NOTE}
        self.edit("r2", lambda m: m.update(acknowledged_unknown=[legacy]))
        self.assertEqual(schema_validate(self.manifest("r2"), schemas.manifest_schema()), [])
        with self.assertRaisesRegex(ManifestError, r"upload_gate \[attempt 1"):
            self.pipe("r2").run(resume=True)
        with self.assertRaisesRegex(ConfigError, "names no unacknowledged uncertain attempt: r1/deploy_gate#1"):
            self.pipe("r2", ack=["r1/upload_gate#1", "r1/deploy_gate#1@" + UPLOAD_TX]).run(resume=True)  # wrong step
        self.pipe("r2", ack=["r1/upload_gate#1"]).run(resume=True)  # the hash part is optional, the binding is not
        self.assertEqual(self.acks()[-1], ("r1", ["upload_gate"], [(1, UPLOAD_TX, "unknown")]))

    def test_acknowledgement_authorises_no_resend_and_leaves_the_other_run_untouched(self):
        self.r1_unknown()
        before = self.manifest_path("r1").read_bytes()
        self.pipe("r2", ack=["r1"]).run()
        self.assertEqual(self.manifest_path("r1").read_bytes(), before)
        with self.assertRaises(ReconcileRequired):
            self.pipe("r1").run(resume=True, retry_failed=True)
        self.assertEqual(self.uploads(), 2, "r1 never re-sent its uncertain upload")
        self.assertEqual(self.statuses("r1")["upload_gate"], "unknown")

    def test_re_evaluated_before_every_write(self):
        self.r1_unknown()
        p = self.pipe("r2", ack=["r1"])
        done = []

        def refresh():  # runs at the top of every pre-write check
            if not done:
                done.append(1)
                self.add_interrupted_attempt()  # appears in r1 after r2 was opened
            return dict(GIT)

        p.git_refresh = refresh
        with self.assertRaisesRegex(NetworkWriteRefused, r"appeared in run\(s\) r1 .*attempt 2.*after this run was opened"):
            p.run()
        self.assertEqual(self.uploads(), 1, "r2 wrote nothing")
        self.assertEqual(self.statuses("r2")["upload_gate"], "pending")
        self.pipe("r2", ack=["r1/upload_gate#2@none"]).run(resume=True)
        self.assertEqual(self.statuses("r2")["deploy_gate"], "succeeded")

    def test_running_write_without_attempt_record_needs_the_run_id(self):
        self.r1_unknown()
        self.edit("r1", lambda m: mf.step(m, "deploy_gate").update(status="running"))  # hand-edited: no attempt
        ident = uncertain_runs(self.state, None)["r1"]["attempts"]["deploy_gate"]
        self.assertEqual((ident["attempt"], pl.ack_token(ident)), (None, "r1"))
        with self.assertRaisesRegex(ManifestError, r"deploy_gate interrupted \[attempt None, no hash; token r1\]"):
            self.pipe("r2", ack=["r1/upload_gate#1"]).run()
        self.pipe("r2", ack=["r1"]).run()
        self.assertEqual(self.acks(), [("r1", ["upload_gate", "deploy_gate"],
                                        [(1, UPLOAD_TX, "unknown"), (None, None, "interrupted")])])

    def test_tokens_are_validated(self):
        p = self.pipe("r2")
        for bad in ("r1/upload_gate", "r1/upload_gate#0", "r1#1", "r1/upload_gate#1@ABC", "r1/upload_gate#1@" + "a" * 63,
                    "/upload_gate#1", "r1/Upload#1", "r1 /x#1"):
            p.acknowledge_unknown = [bad]
            with self.assertRaisesRegex(ConfigError, "expected RUN_ID or RUN_ID/STEP#ATTEMPT", msg=bad):
                p._ack_tokens()
        p.acknowledge_unknown = ["r1", "r1/upload_gate#3", "r1/upload_gate#3@none", "r-1.x_y/a.b-c#12@" + UPLOAD_TX]
        whole, exact = p._ack_tokens()
        self.assertEqual((whole, [e[1:] for e in exact]),
                         ({"r1"}, [("r1", "upload_gate", 3, None), ("r1", "upload_gate", 3, "none"),
                                   ("r-1.x_y", "a.b-c", 12, UPLOAD_TX)]))


class SubmissionBoundary(I04Case):
    def stop_before_spawn(self, p, exc=KeyboardInterrupt):
        real = p.cli.argv

        def argv(args):
            if " ".join(args[:2]) == "contract upload":
                raise exc()
            return real(args)

        p.cli.argv = argv
        return p

    def test_interrupted_before_the_spawn_is_not_uncertain_and_reruns(self):
        with self.assertRaises(KeyboardInterrupt):
            self.stop_before_spawn(self.pipe("r1")).run()
        step = mf.step(self.manifest("r1"), "upload_gate")
        self.assertEqual((step["status"], step["attempts_log"][-1]["submission"]), ("running", "not_started"))
        self.assertEqual(self.uploads(), 0)
        self.assertEqual(uncertain_runs(self.state, None), {})
        (self.state / "runs" / "r1" / ".lock").write_text(str(os.getpid()))
        self.assertEqual(uncertain_runs(self.state, None)["r1"]["in_progress"], ["upload_gate"], "live: still in flight")
        (self.state / "runs" / "r1" / ".lock").unlink()
        self.pipe("r2").run()  # nothing uncertain: no acknowledgement needed
        self.pipe("r1").run(resume=True)
        step = mf.step(self.manifest("r1"), "upload_gate")
        self.assertEqual([(a["attempt"], a["status"], a["submission"]) for a in step["attempts_log"]],
                         [(1, "interrupted", "not_started"), (2, "succeeded", "started")])
        self.assertIn("rerun_after_presubmission_interrupt", [e["event"] for e in self.manifest("r1")["history"]])
        self.assertEqual(self.uploads(), 2, "r2 and r1 attempt 2 only")

    def test_interrupted_after_the_spawn_is_uncertain(self):
        p = self.pipe("r1")
        real = p.cli.run

        def run(args, **kw):
            if " ".join(args[:2]) == "contract upload":
                raise KeyboardInterrupt  # the CLI may already have signed and sent
            return real(args, **kw)

        p.cli.run = run
        with self.assertRaises(KeyboardInterrupt):
            p.run()
        self.assertEqual(mf.step(self.manifest("r1"), "upload_gate")["attempts_log"][-1]["submission"], "started")
        found = uncertain_runs(self.state, None)["r1"]
        self.assertEqual((found["interrupted"], pl.ack_token(found["attempts"]["upload_gate"])),
                         (["upload_gate"], "r1/upload_gate#1@none"))
        with self.assertRaises(ReconcileRequired):
            self.pipe("r1").run(resume=True)
        self.assertEqual(self.statuses("r1")["upload_gate"], "unknown")

    def test_failure_to_persist_the_marker_never_spawns(self):
        p = self.pipe("r1")
        real = p.save

        def save():
            att = (mf.step(p.manifest, "upload_gate")["attempts_log"] or [{}])[-1]
            if att.get("submission") == "started" and att.get("status") == "running":
                raise OSError("disk full")
            return real()

        p.save = save
        with self.assertRaises(OSError):
            p.run()
        self.assertEqual(self.uploads(), 0)
        self.assertEqual(mf.step(self.manifest("r1"), "upload_gate")["attempts_log"][-1]["submission"], "not_started")
        self.assertEqual(uncertain_runs(self.state, None), {})

    def test_write_attempt_without_marker_is_uncertain(self):
        with self.assertRaises(KeyboardInterrupt):
            self.stop_before_spawn(self.pipe("r1")).run()
        self.edit("r1", lambda m: mf.step(m, "upload_gate")["attempts_log"][-1].pop("submission"))  # older manifest
        self.assertEqual(uncertain_runs(self.state, None)["r1"]["interrupted"], ["upload_gate"])
        with self.assertRaises(ReconcileRequired):
            self.pipe("r1").run(resume=True)

    def test_marker_consistency(self):
        self.pipe("r1").run()
        m = self.manifest("r1")
        self.assertEqual(mf.validate(m, plan=tp.test_plan(), strict=True), [])
        att = mf.step(m, "upload_gate")["attempts_log"][-1]
        att["submission"] = "not_started"
        self.assertIn("printed hash but submission=not_started", "\n".join(mf.validate(m)))
        att["submission"] = "maybe"
        self.assertIn("invalid submission marker", "\n".join(mf.validate(m)))
        att["submission"] = "started"
        mf.step(m, "confirm")["attempts_log"][-1]["submission"] = "started"
        self.assertIn("confirm: attempt 1 has an invalid submission marker", "\n".join(mf.validate(m)))
        self.assertNotIn("submission", mf.step(self.manifest("r1"), "fetch_gate")["attempts_log"][-1])


class Abandonment(I04Case):
    def test_abandoned_run_never_writes_or_resumes_and_resolves_nothing(self):
        self.r1_unknown()
        with self.assertRaisesRegex(ConfigError, "note is required"):
            abandon(self.manifest_path("r1"), " ")
        m = abandon(self.manifest_path("r1"), "operator gave up on r1")
        self.assertEqual((m["abandoned"]["effect"], m["abandoned"]["uncertain_attempts"]),
                         (pl.ABANDON_NOTE, ["r1/upload_gate#1@" + UPLOAD_TX]))
        self.assertEqual(schema_validate(self.manifest("r1"), schemas.manifest_schema()), [])
        with self.assertRaisesRegex(ManifestError, "already abandoned"):
            abandon(self.manifest_path("r1"), "again")
        for retry in (False, True):
            with self.assertRaisesRegex(ManifestError, "was abandoned"):
                self.pipe("r1").run(resume=True, retry_failed=retry)
        found = uncertain_runs(self.state, None)["r1"]
        self.assertEqual((found["abandoned"], found["unknown"]), (True, ["upload_gate"]))
        with self.assertRaisesRegex(ManifestError, r"r1 \(abandoned\) \(upload_gate \[attempt 1"):
            self.pipe("r2").run()  # abandonment is not a resolution
        self.reconcile("upload_gate", "failed_onchain", {}, response=failed(UPLOAD_TX, 80))  # facts may still be recorded
        self.assertNotIn("r1", uncertain_runs(self.state, None))
        self.pipe("r2").run()
        self.assertEqual(self.uploads(), 2)

    def test_pre_write_check_refuses_an_abandoned_manifest(self):
        p = self.pipe("r1")
        p._open(False, False)
        p.manifest["abandoned"] = {"at": mf.now(), "note": "x", "effect": pl.ABANDON_NOTE, "uncertain_attempts": []}
        spec = next(s for s in p.plan["steps"] if s["id"] == "upload_gate")
        with self.assertRaisesRegex(NetworkWriteRefused, "abandoned"):
            p._pre_write_checks(spec)

    def test_abandon_refused_while_the_run_is_live_and_keeps_its_namespace(self):
        self.r1_unknown()
        (self.state / "runs" / "r1" / ".lock").write_text(str(os.getpid()))
        with self.assertRaisesRegex(ManifestError, "locked by running process"):
            abandon(self.manifest_path("r1"), "x")
        (self.state / "runs" / "r1" / ".lock").unlink()
        self.edit("r1", lambda m: m.update(salt_namespace="v2-scn-c"))
        abandon(self.manifest_path("r1"), "x")
        self.assertEqual(namespace_runs(self.state, "v2-scn-c", None), ["r1"], "the namespace stays occupied")


class CliAndSchema(I04Case):
    def mt7(self, *args):
        r = subprocess.run([str(SCRIPTS / "mt7"), "--state-dir", str(self.state), "deploy", *args],
                           env={"PATH": os.environ["PATH"], "HOME": str(self.home)}, capture_output=True, text=True)
        return r.returncode, r.stdout, r.stderr

    def test_uncertain_and_abandon_commands(self):
        self.r1_unknown()
        code, out, err = self.mt7("uncertain")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["r1"]["attempts"],
                         [{"step": "upload_gate", "condition": "unknown", "attempt": 1, "tx_hash": UPLOAD_TX,
                           "token": "r1/upload_gate#1@" + UPLOAD_TX}])
        code, out, err = self.mt7("abandon", "--run-id", "r1", "--note", "stop")
        self.assertEqual(code, 0, err)
        self.assertIn("still uncertain for every other run: r1/upload_gate#1@" + UPLOAD_TX, out)
        code, out, _ = self.mt7("status", "--run-id", "r1")
        self.assertIn("ABANDONED", out)
        self.assertIn("submission=started", out)
        code, _, err = self.mt7("abandon", "--run-id", "r1", "--note", "stop")
        self.assertEqual(code, 5, err)
        self.assertTrue(json.loads(self.mt7("uncertain")[1])["r1"]["abandoned"])

    def test_schema_and_constants_agree(self):
        self.r1_unknown()
        self.pipe("r2", ack=["r1"]).run()
        abandon(self.manifest_path("r1"), "x")
        for run in ("r1", "r2"):
            self.assertEqual(schema_validate(self.manifest(run), schemas.manifest_schema()), [], run)
        props = schemas.manifest_schema()["properties"]
        ack = props["acknowledged_unknown"]["items"]["properties"]
        self.assertEqual((ack["note"]["const"], ack["binding"]["const"]), (pl.ACK_NOTE, pl.ACK_BINDING))
        self.assertEqual(props["abandoned"]["properties"]["effect"]["const"], pl.ABANDON_NOTE)
        attempt = props["steps"]["items"]["properties"]["attempts_log"]["items"]["properties"]
        self.assertEqual(tuple(attempt["submission"]["enum"]), pl.SUBMISSION_STATES)
        bad = self.manifest("r2")
        bad["acknowledged_unknown"][0]["steps"] = ["deploy_gate"]
        self.assertIn("steps do not match the bound attempts", "\n".join(mf.validate(bad)))
        bad["acknowledged_unknown"][0]["run_id"] = "r2"
        self.assertIn("names this run itself", "\n".join(mf.validate(bad)))

    def test_parsers(self):
        from mandate_testnet import cli
        args = cli.build_parser().parse_args(["deploy", "abandon", "--run-id", "r1", "--note", "n"])
        self.assertIs(args.fn, cli.cmd_deploy_abandon)
        self.assertIs(cli.build_parser().parse_args(["deploy", "uncertain"]).fn, cli.cmd_deploy_uncertain)
        args = cli.build_parser().parse_args(["deploy", "resume", "--run-id", "r2", "--acknowledge-unknown",
                                              "r1/upload_gate#2@none"])
        self.assertEqual(args.acknowledge_unknown, ["r1/upload_gate#2@none"])


if __name__ == "__main__":
    unittest.main()
