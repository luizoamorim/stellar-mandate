"""End-to-end through the `mt7` shell wrapper: exit codes propagate to the shell."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from _support import FAKE_SEED_SHAPE, REPO, SCRIPTS

from test_evidence import as_local, base

MT7 = SCRIPTS / "mt7"


PRIVATE = Path(tempfile.mkdtemp(prefix="mt7-cli-private-")) / "private"  # never the real private dir


def mt7(*args, env=None):
    full_env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp"), "MT7_PRIVATE_DIR": str(PRIVATE)}
    full_env.update(env or {})
    return subprocess.run([str(MT7), *args], capture_output=True, text=True, env=full_env, timeout=120)


class Wrapper(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mt7-cli-"))
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

    def test_help_and_exit_code_table(self):
        self.assertEqual(mt7("--help").returncode, 0)
        out = mt7("exit-codes").stdout
        self.assertIn("8  network write refused", out)

    def test_usage_error_is_nonzero(self):
        self.assertEqual(mt7("no-such-command").returncode, 2)

    def test_phase1_run_stops_blocked_with_exit_4(self):
        r = mt7("--state-dir", str(self.tmp / "state"), "deploy", "run", "--run-id", "t1")
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertIn("blocked by: I-01", r.stderr)
        r = mt7("--state-dir", str(self.tmp / "state"), "deploy", "validate", "--run-id", "t1")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_resume_of_missing_run_is_manifest_error(self):
        r = mt7("--state-dir", str(self.tmp / "state"), "deploy", "resume", "--run-id", "nope")
        self.assertEqual(r.returncode, 5)

    def test_wrong_network_config_exit_2(self):
        cfg = json.loads((REPO / "infra/testnet/network.testnet.json").read_text())
        cfg["network_passphrase"] = "Public Global Stellar Network ; September 2015"
        path = self.tmp / "net.json"
        path.write_text(json.dumps(cfg))
        r = mt7("--network-config", str(path), "network")
        self.assertEqual(r.returncode, 2)
        self.assertIn("mainnet", r.stderr)

    def test_invalid_write_unlock_value_exit_2(self):
        self.assertEqual(mt7("network", env={"MT7_ALLOW_NETWORK_WRITES": "1"}).returncode, 2)

    def test_evidence_validate_exit_codes(self):
        good = self.tmp / "good.json"
        good.write_text(json.dumps(as_local(base())))
        self.assertEqual(mt7("evidence", "validate", str(good)).returncode, 9, "fixtures refused by default")
        self.assertEqual(mt7("evidence", "validate", "--allow-fixtures", str(good)).returncode, 0)
        bad = self.tmp / "bad.json"
        doc = base()
        doc["transaction"]["hash"] = None
        bad.write_text(json.dumps(doc))
        r = mt7("evidence", "validate", "--allow-fixtures", str(bad))
        self.assertEqual(r.returncode, 9)
        self.assertIn("INVALID", r.stderr)
        wrong = self.tmp / "wrong.json"
        doc = base()
        doc["scenario"]["step"] = 2  # Ember's step, Nova's evidence
        wrong.write_text(json.dumps(doc))
        r = mt7("evidence", "validate", "--allow-fixtures", str(wrong))
        self.assertEqual(r.returncode, 9)
        self.assertIn("operation.actor", r.stderr)

    def test_committed_examples_and_feeds(self):
        ex = REPO / "infra/testnet/examples"
        self.assertEqual(mt7("evidence", "validate", "--allow-fixtures", *map(str, sorted(ex.glob("evidence.*.json")))).returncode, 0)
        self.assertEqual(mt7("feed", "validate", str(ex / "feed.empty.json")).returncode, 0)
        self.assertEqual(mt7("feed", "validate", str(ex / "feed.fixture.json")).returncode, 9, "fixture feed refused by default")
        self.assertEqual(mt7("feed", "validate", "--allow-fixtures", str(ex / "feed.fixture.json")).returncode, 0)
        self.assertEqual(mt7("schema", "check").returncode, 0)

    def test_preflight_levels_and_exit_codes(self):
        existed = PRIVATE.exists()
        r = mt7("preflight", "--json")
        report = json.loads(r.stdout)
        if r.returncode == 3:
            missing = [c["id"] for c in report["checks"] if c["status"] == "fail" and c["level"] == "infrastructure_prepared"]
            self.skipTest("reference toolchain not on PATH in this environment: " + ", ".join(missing))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(report["readiness"]["infrastructure_prepared"]["ready"])
        self.assertTrue(report["readiness"]["contracts_built"]["ready"], "artifact set task-004 integrated and verified")
        self.assertEqual(mt7("preflight", "--require", "contracts_built").returncode, 0)
        for level in ("configuration_validated", "deployment_authorized", "deployment_confirmed", "demonstration_ready"):
            self.assertFalse(report["readiness"][level]["ready"], level)
            self.assertEqual(mt7("preflight", "--require", level).returncode, 4, level)
        self.assertEqual(mt7("preflight", "--require-deploy-ready").returncode, 4)
        self.assertEqual(PRIVATE.exists(), existed, "preflight never creates the private directory")

    def test_predict_is_offline_and_deterministic(self):
        r = mt7("deploy", "predict", "--run-id", "demo-1", "--deployer-address", "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF")
        self.assertEqual(r.returncode, 0, r.stderr)
        out = json.loads(r.stdout)
        self.assertEqual(list(out["contracts"]), ["demo_identity", "mandate_gate", "executor", "rwa_token"])
        self.assertEqual(len({c["contract_id"] for c in out["contracts"].values()}), 4)

    def test_state_dir_inside_repository_refused(self):
        r = mt7("--state-dir", str(REPO / "target" / "testnet"), "deploy", "run", "--run-id", "t1")
        self.assertEqual(r.returncode, 2)
        self.assertIn("outside the repository", r.stderr)

    def test_sanitize_roundtrip(self):
        raw = base()
        raw["outcome"]["note"] = FAKE_SEED_SHAPE
        src, dst = self.tmp / "raw.json", self.tmp / "clean.json"
        src.write_text(json.dumps(raw))
        self.assertEqual(mt7("evidence", "sanitize", str(src), str(dst)).returncode, 0)
        self.assertNotIn(FAKE_SEED_SHAPE, dst.read_text())
        self.assertEqual(mt7("evidence", "validate", "--allow-fixtures", str(dst)).returncode, 0)

    def test_feed_build_without_evidence(self):
        out = self.tmp / "feed.json"
        r = mt7("feed", "build", "--out", str(out))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(mt7("feed", "validate", str(out)).returncode, 0)

    def test_scenarios_and_identities(self):
        self.assertEqual(mt7("scenarios", "check").returncode, 0)
        self.assertIn("final: balance=850 allowance=250", mt7("scenarios", "show").stdout)
        self.assertEqual(mt7("identities").returncode, 0)

    def test_bad_contract_id_input_exit_2(self):
        self.assertEqual(mt7("contract-id", "--deployer", "GBAD", "--salt", "00").returncode, 2)


if __name__ == "__main__":
    unittest.main()
