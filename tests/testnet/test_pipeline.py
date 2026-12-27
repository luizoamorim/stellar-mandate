"""Pipeline: command classification, plan validation, execution with a fake
CLI, failure propagation, write guard, interruption/resume, reconciliation and
manifest consistency (R1: P0-02, P1-02, manifest P0/P1)."""

import json
import os
import unittest

from _support import FAKE_CONTRACT, FAKE_CONTRACT_2, FAKE_SEED_SHAPE, GIT, INFRA, ZERO_ACCOUNT, TempRepo, WASM_BYTES

from mandate_testnet import manifest as mf
from mandate_testnet import strkey
from mandate_testnet.artifacts import sha256_file
from mandate_testnet.config import TESTNET_PASSPHRASE, ensure_private_dir
from mandate_testnet.errors import (
    ArtifactError,
    Blocked,
    CommandFailed,
    ConfigError,
    ManifestError,
    NetworkWriteRefused,
    ReconcileRequired,
)
from mandate_testnet.pipeline import (
    PLAN_SCHEMA,
    Context,
    Pipeline,
    constructor_inputs,
    load_plan,
    plan_problems,
    plan_status,
    reconcile,
    validate_plan,
)
from mandate_testnet.stellar_cli import StellarCli, classify

RUN = "r1"
GATE_ID = strkey.contract_id_from_account(TESTNET_PASSPHRASE, ZERO_ACCOUNT, mf.sha256_text(f"mt7|{RUN}|gate"))
TX = "ab" * 32  # deploy hash printed by the fake CLI
UPLOAD_TX = "cd" * 32


def success(tx, ledger=100):
    return {"status": "SUCCESS", "txHash": tx, "ledger": ledger, "latestLedger": ledger + 10}


def failed(tx, ledger=100):
    return {"status": "FAILED", "txHash": tx, "ledger": ledger, "latestLedger": ledger + 10}


def not_found(latest=50):
    return {"status": "NOT_FOUND", "latestLedger": latest, "oldestLedger": 1}


def test_plan(writes_allowed=True):
    return {
        "schema_version": PLAN_SCHEMA,
        "phase": 99,
        "network_writes_allowed": writes_allowed,
        "contracts": {"gate": {"package": "gate", "artifact": "build/gate.wasm", "blocked_by": [],
                               "constructor": {"abi_status": "decided", "params": []}}},
        "steps": [
            {"id": "register", "kind": "builtin", "builtin": "register_artifacts", "params": {}},
            {"id": "verify", "kind": "builtin", "builtin": "verify_artifacts", "depends_on": ["register"]},
            {"id": "derive", "kind": "builtin", "builtin": "derive_contract_ids",
             "params": {"deployer_address": "{deployer}", "salts": {"gate": "{salt:gate}"}}},
            {"id": "confirm", "kind": "stellar", "network": "none", "confirms": "deployer", "depends_on": ["derive"],
             "stellar_args": ["keys", "public-key", "{identity:deployer}"],
             "capture": {"type": "account_id", "as": "address"}, "expect": {"address": "{deployer}"}},
            {"id": "upload_gate", "kind": "stellar", "network": "write", "depends_on": ["verify", "confirm"],
             "stellar_args": ["contract", "upload", "--wasm", "{artifact:gate.path}", "--optimize=false",
                              "--source-account", "{identity:deployer}"],
             "capture": {"type": "hex64", "as": "wasm_hash"}, "expect": {"wasm_hash": "{artifact:gate.sha256}"}},
            {"id": "deploy_gate", "kind": "stellar", "network": "write", "constructs": "gate",
             "depends_on": ["upload_gate", "derive", "confirm"],
             "stellar_args": ["contract", "deploy", "--wasm-hash", "{out:upload_gate.wasm_hash}", "--salt", "{salt:gate}",
                              "--source-account", "{identity:deployer}"],
             "capture": {"type": "contract_id", "as": "contract_id"},
             "expect": {"contract_id": "{out:derive.gate_contract_id}"}, "required_outputs": ["contract_id"]},
            {"id": "record_gate", "kind": "builtin", "builtin": "record_contract", "depends_on": ["deploy_gate"],
             "params": {"role": "gate", "contract_id": "{out:deploy_gate.contract_id}", "wasm_hash": "{out:upload_gate.wasm_hash}"}},
            {"id": "fetch_gate", "kind": "stellar", "network": "read", "depends_on": ["record_gate"],
             "stellar_args": ["contract", "fetch", "--id", "{out:deploy_gate.contract_id}", "--out-file", "{run_dir}/fetched/gate.wasm"]},
            {"id": "compare_gate", "kind": "builtin", "builtin": "compare_fetched_wasm", "depends_on": ["fetch_gate", "register"],
             "params": {"fetched_path": "{run_dir}/fetched/gate.wasm", "expected_sha256": "{artifact:gate.sha256}"}},
            {"id": "read_gate", "kind": "stellar", "network": "read", "depends_on": ["record_gate"],
             "stellar_args": ["contract", "invoke", "--id", "{out:record_gate.contract_id}", "--source-account",
                              "{identity:deployer}", "--send=no", "--", "config"]},
        ],
    }


class PipelineCase(TempRepo):
    def setUp(self):
        super().setUp()
        self.gate = self.wasm("gate.wasm")
        self.behavior = {"contract_id": GATE_ID, "fetch_source": str(self.gate), "address": ZERO_ACCOUNT}
        self.environ = {"HOME": str(self.home), "MT7_ALLOW_NETWORK_WRITES": "testnet"}
        self.state = self.tmp / "state"
        self.responses = {}  # tx hash -> synthetic getTransaction result
        self.confirm_calls = []

    def confirm(self, tx_hash):
        self.confirm_calls.append(tx_hash)
        return self.responses.get(tx_hash, success(tx_hash))

    def make(self, plan=None, execute=True, run=RUN, git=None, environ=None, behavior=None, deployer=ZERO_ACCOUNT,
             confirmer=None):
        plan = plan or test_plan()
        validate_plan(plan)
        sha = mf.sha256_text(json.dumps(plan, sort_keys=True))
        binary = self.fake_stellar(behavior or self.behavior)
        return Pipeline(
            plan, sha, self.cfg(environ=environ or self.environ), self.state / "runs" / run,
            {"deployer": "mt7-deployer"}, git or GIT, stellar_bin=binary,
            base_env={"PATH": os.environ["PATH"], "HOME": str(self.home), "STELLAR_ACCOUNT": "should-not-leak"},
            execute=execute, deployer=deployer, state_dir=self.state,
            confirmer=confirmer or self.confirm, sleep=lambda s: None, confirm_attempts=2,
        )

    def manifest_path(self, run=RUN):
        return self.state / "runs" / run / "manifest.json"

    def manifest(self, run=RUN):
        return mf.load(self.manifest_path(run))

    def statuses(self, run=RUN):
        return {s["id"]: s["status"] for s in self.manifest(run)["steps"]}

    def cmds(self):
        return [" ".join(c["argv"][:2]) for c in self.calls()]

    def reconcile(self, step, outcome, outputs, note="checked getTransaction", basis=None, plan=None, response=None):
        return reconcile(self.manifest_path(), plan or test_plan(), self.cfg(environ=self.environ),
                         {"deployer": "mt7-deployer"}, step, outcome, outputs, note, basis=basis, terminal_response=response)


class Classification(unittest.TestCase):
    def test_effects_are_derived_from_argv(self):
        self.assertEqual(classify(["contract", "build", "--locked"]), "local")
        self.assertEqual(classify(["keys", "public-key", "mt7-x"]), "local")
        self.assertEqual(classify(["contract", "info", "interface", "--wasm", "x.wasm"]), "local")
        self.assertEqual(classify(["contract", "info", "interface", "--contract-id", "C"]), "read")
        self.assertEqual(classify(["contract", "fetch", "--id", "C"]), "read")
        self.assertEqual(classify(["contract", "invoke", "--id", "C", "--send=no", "--", "f"]), "read")
        self.assertEqual(classify(["contract", "invoke", "--id", "C", "--send", "no", "--", "f"]), "read")
        self.assertEqual(classify(["contract", "invoke", "--id", "C", "--", "f"]), "write")
        self.assertEqual(classify(["contract", "invoke", "--id", "C", "--send=default", "--", "f"]), "write")
        self.assertEqual(classify(["contract", "deploy", "--wasm-hash", "h"]), "write")
        self.assertEqual(classify(["keys", "fund", "mt7-x"]), "write")

    def test_indeterminate_or_forbidden_commands_refused(self):
        for args in (["contract", "invoke", "--id", "C", "--send=yes", "--", "f"],
                     ["contract", "invoke", "--id", "C", "--build-only", "--", "f"],
                     ["contract", "invoke", "--is-view", "--id", "C"],
                     ["contract", "frobnicate"], ["snapshot", "create"], ["keys", "secret", "mt7-x"],
                     ["contract", "build", "--pull"], ["contract", "info", "interface"],
                     ["contract", "deploy", "--wasm-hash", "h", "--sign-with-lab"]):
            with self.assertRaises(ConfigError, msg=args):
                classify(args)


class PlanValidation(unittest.TestCase):
    def problems(self, mutate):
        plan = test_plan()
        mutate(plan)
        return "\n".join(plan_problems(plan))

    def test_test_plan_is_valid(self):
        self.assertEqual(plan_problems(test_plan()), [])

    def test_read_declaration_cannot_hide_a_submission(self):
        def m(p):
            p["steps"][-1]["stellar_args"] = [a for a in p["steps"][-1]["stellar_args"] if a != "--send=no"]
        self.assertIn("declared network=read but the command's verified effect is write", self.problems(m))

    def test_write_cannot_be_declared_local(self):
        self.assertIn("verified effect is write", self.problems(lambda p: p["steps"][4].update(network="none")))

    def test_output_placeholder_needs_a_declared_dependency(self):
        self.assertIn("without depending on it", self.problems(lambda p: p["steps"][7].update(depends_on=["verify"])))

    def test_artifact_placeholder_needs_registration_dependency(self):
        self.assertIn("without depending on register_artifacts",
                      self.problems(lambda p: p["steps"][8].update(depends_on=["fetch_gate"]) or p["steps"][7].update(depends_on=["derive"])))

    def test_incomplete_or_pending_steps_must_be_blocked(self):
        self.assertIn("incomplete command", self.problems(lambda p: p["steps"][-1].update(stellar_args=p["steps"][-1]["stellar_args"][:-1])))
        self.assertIn("PENDING marker", self.problems(lambda p: p["steps"][2].update(note="PENDING A-02")))
        self.assertIn("only a blocked step may omit", self.problems(lambda p: p["steps"][-1].pop("stellar_args")))
        self.assertIn("constructor ABI of gate is not decided",
                      self.problems(lambda p: p["contracts"]["gate"]["constructor"].update(abi_status="pending")))

    def test_builtins_are_offline(self):
        self.assertIn("builtins are offline", self.problems(lambda p: p["steps"][0].update(network="read")))


class CommittedPlan(unittest.TestCase):
    def setUp(self):
        self.plan, _ = load_plan(INFRA / "deploy-plan.json")
        self.steps = {s["id"]: s for s in self.plan["steps"]}

    def test_locked_blocked_and_incomplete(self):
        self.assertFalse(self.plan["network_writes_allowed"])
        status = plan_status(self.plan)
        self.assertFalse(status["complete"])
        blocked = set()
        for s in self.plan["steps"]:  # blocked directly or through a dependency
            if s.get("blocked_by") or any(d in blocked for d in s.get("depends_on", [])):
                blocked.add(s["id"])
            if s.get("network") == "write":
                self.assertIn(s["id"], blocked, f"{s['id']} must be blocked in phase 1")
        for s in self.plan["steps"]:
            if s["id"].startswith("upload_"):
                self.assertEqual(sorted(s["blocked_by"]), ["I-01", "I-04"], "E-01 decided (v2), R-04 closed (Codex A final), I-04 open")

    def test_decided_initialisation_order(self):
        order = [s["constructs"] for s in self.plan["steps"] if s.get("constructs")]
        self.assertEqual(order, ["demo_identity", "mandate_gate", "executor", "rwa_token"])
        self.assertEqual(self.plan["deployment_order"], order)
        ids = [s["id"] for s in self.plan["steps"]]
        self.assertLess(ids.index("derive_contract_ids"), ids.index("deploy_demo_identity"))
        self.assertLess(ids.index("compare_rwa_token"), ids.index("set_eligible_holder"), "code verification precedes bootstrap")
        self.assertLess(ids.index("verify_token_compliance"), ids.index("set_eligible_holder"))
        self.assertLess(ids.index("verify_gate_config"), ids.index("mint_initial_balance"))
        self.assertNotIn("configure_executor_approval", ids, "Gate binds the Executor at construction; no setter")

    def test_executor_constructor_and_explicit_dependencies(self):
        ex = self.steps["deploy_executor"]
        self.assertEqual(ex["stellar_args"][-3:], ["--", "--gate", "{out:record_mandate_gate.contract_id}"])
        for dep in ("record_mandate_gate", "compare_mandate_gate", "derive_contract_ids", "confirm_deployer"):
            self.assertIn(dep, ex["depends_on"])
        self.assertEqual(self.plan["contracts"]["executor"]["constructor"]["params"], ["gate"])
        self.assertIn("WrongWiring", self.plan["contracts"]["executor"]["constructor"]["decided"])
        token = self.steps["deploy_rwa_token"]
        for dep in ("record_demo_identity", "record_mandate_gate", "record_executor"):
            self.assertIn(dep, token["depends_on"])

    def test_reads_never_submit_and_bootstrap_is_split(self):
        for s in self.plan["steps"]:
            if s.get("network") == "read" and (s.get("stellar_args") or [])[:2] == ["contract", "invoke"]:
                self.assertIn("--send=no", s["stellar_args"], s["id"])
        for sid in ("set_eligible_holder", "set_eligible_atlas_fund", "set_eligible_vega_fund",
                    "issue_mandate_m01", "issue_mandate_m02"):
            self.assertEqual(self.steps[sid]["network"], "write")

    def test_derivation_needs_only_the_public_address(self):
        derive = self.steps["derive_contract_ids"]
        self.assertEqual(derive["params"]["deployer_address"], "{deployer}")
        self.assertFalse(derive.get("blocked_by"))
        self.assertFalse(derive.get("depends_on"))

    def test_executor_argv_with_fake_manifest(self):
        """The effective argv places the predicted Gate id after the injected flags."""
        tmp = TempRepo("setUp")
        tmp.setUp()
        try:
            cfg = tmp.cfg()
            manifest = {"run_id": RUN, "deployer": {"address": ZERO_ACCOUNT},
                        "steps": [{"id": "upload_executor", "outputs": {"wasm_hash": "cd" * 32}},
                                  {"id": "record_mandate_gate", "outputs": {"contract_id": FAKE_CONTRACT}}]}
            args = Context(cfg, manifest, tmp.tmp / "run", {"deployer": "mt7-deployer"}).resolve(self.steps["deploy_executor"]["stellar_args"])
            argv = StellarCli(cfg).argv(args)
            cut = argv.index("--")
            self.assertEqual(argv[cut:], ["--", "--gate", FAKE_CONTRACT])
            self.assertIn("--network-passphrase", argv[:cut])
            self.assertEqual(argv[argv.index("--salt") + 1], mf.sha256_text(f"mt7|{RUN}|executor"))
        finally:
            tmp.doCleanups()


class HappyPath(PipelineCase):
    def test_full_run_records_everything_and_isolates_cli(self):
        m = self.make().run()
        self.assertTrue(all(s["status"] == "succeeded" for s in m["steps"]))
        self.assertEqual(m["contracts"]["gate"]["contract_id"], GATE_ID)
        self.assertEqual(m["contracts"]["gate"]["expected_contract_id"], GATE_ID)
        self.assertEqual(m["contracts"]["gate"]["wasm_hash"], sha256_file(self.gate))
        self.assertEqual(self.cmds(), ["keys public-key", "contract upload", "contract deploy", "contract fetch", "contract invoke"])
        for call in self.calls():
            self.assertNotIn("STELLAR_ACCOUNT", call["env"])
            self.assertEqual(call["env"]["HOME"], str(self.private / "cli-home"), "dedicated HOME for the CLI")
            self.assertIn("--config-dir", call["argv"])
            self.assertEqual(call["argv"][call["argv"].index("--config-dir") + 1], str(self.private / "stellar"))
        self.assertEqual(os.stat(self.private / "cli-home").st_mode & 0o777, 0o700)
        for sub in ("", "logs", "fetched"):
            self.assertEqual(os.stat(self.state / "runs" / RUN / sub).st_mode & 0o777, 0o700, sub or "run dir")
        self.assertEqual(os.stat(self.state / "runs").st_mode & 0o777, 0o700)
        deploy = [c for c in self.calls() if c["argv"][:2] == ["contract", "deploy"]][0]
        self.assertIn(TESTNET_PASSPHRASE, deploy["argv"])
        self.assertEqual(m["steps"][5]["outputs"]["tx_hash"], TX, "tx hash printed by the CLI is recorded")
        self.assertEqual(mf.validate(m, plan=test_plan(), repo_root=self.root, run_id=RUN), [])
        self.assertIsNotNone(m["deployer"]["confirmed_at"])
        text = json.dumps(m["steps"])
        self.assertNotIn(str(self.root), text, "absolute paths must be relativised")
        self.assertNotIn(str(self.private), text, "private paths must be masked")

    def test_manifest_conforms_to_committed_schema(self):
        from mandate_testnet.jsonschema_lite import validate
        from mandate_testnet.schemas import manifest_schema

        self.assertEqual(validate(self.make().run(), manifest_schema()), [])

    def test_salt_is_deterministic_per_run(self):
        self.make().run()
        deploy = [c for c in self.calls() if c["argv"][:2] == ["contract", "deploy"]][0]["argv"]
        self.assertEqual(deploy[deploy.index("--salt") + 1], mf.sha256_text("mt7|r1|gate"))

    def test_resume_after_success_does_not_repeat_commands(self):
        self.make().run()
        before = len(self.calls())
        self.make().run(resume=True)
        self.assertEqual(len(self.calls()), before)

    def test_new_run_in_existing_dir_refused(self):
        self.make().run()
        with self.assertRaises(ManifestError):
            self.make().run()

    def test_deployed_id_must_equal_prediction(self):
        with self.assertRaises(ReconcileRequired):
            self.make(behavior=dict(self.behavior, contract_id=FAKE_CONTRACT)).run()
        self.assertEqual(self.statuses()["deploy_gate"], "unknown")


class FailurePropagation(PipelineCase):
    def test_read_step_failure_raises_with_exit_code_and_sanitized_log(self):
        beh = dict(self.behavior, fail={"contract fetch": {"code": 3, "stderr": "boom " + FAKE_SEED_SHAPE}})
        with self.assertRaises(CommandFailed) as ctx:
            self.make(behavior=beh).run()
        self.assertEqual(ctx.exception.returncode, 3)
        self.assertNotIn(FAKE_SEED_SHAPE, ctx.exception.stderr_tail)
        self.assertEqual(self.statuses()["fetch_gate"], "failed")
        self.assertEqual(mf.step(self.manifest(), "fetch_gate")["error"]["returncode"], 3)
        log = (self.state / "runs/r1/logs/fetch_gate.log").read_text()
        self.assertIn("[REDACTED]", log)
        self.assertNotIn(FAKE_SEED_SHAPE, log)

    def test_failed_step_needs_explicit_retry_and_does_not_repeat_writes(self):
        beh = dict(self.behavior, fail={"contract fetch": {"code": 3}})
        with self.assertRaises(CommandFailed):
            self.make(behavior=beh).run()
        with self.assertRaises(CommandFailed):
            self.make(behavior=beh).run(resume=True)
        self.make().run(resume=True, retry_failed=True)
        self.assertEqual(self.cmds().count("contract deploy"), 1)
        self.assertEqual(self.statuses()["compare_gate"], "succeeded")
        self.assertEqual([a["status"] for a in mf.step(self.manifest(), "fetch_gate")["attempts_log"]],
                         ["failed", "succeeded"], "every attempt is kept; a refused resume is not an attempt")

    def test_failed_network_write_becomes_unknown_and_keeps_tx_hash(self):
        beh = dict(self.behavior, fail={"contract deploy": {"code": 1, "stderr": "Transaction hash is " + TX + "\ntimeout"}})
        with self.assertRaises(ReconcileRequired):
            self.make(behavior=beh).run()
        self.assertEqual(self.statuses()["deploy_gate"], "unknown")
        self.assertEqual(mf.step(self.manifest(), "deploy_gate")["attempts_log"][-1]["tx_hash"], TX)
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True, retry_failed=True)

    def test_upload_hash_mismatch_is_caught(self):
        with self.assertRaises(ReconcileRequired):
            self.make(behavior=dict(self.behavior, upload_hash="0" * 64)).run()
        self.assertEqual(self.statuses()["upload_gate"], "unknown")
        self.assertNotIn("contract deploy", self.cmds())

    def test_fetched_bytes_differ(self):
        with self.assertRaises(ArtifactError):
            self.make(behavior=dict(self.behavior, fetch_bytes="tampered")).run()
        self.assertEqual(self.statuses()["compare_gate"], "failed")

    def test_missing_artifact_fails_registration(self):
        self.gate.unlink()
        with self.assertRaises(ArtifactError):
            self.make().run()
        self.assertEqual(self.statuses()["register"], "failed")
        self.assertEqual(self.calls(), [])

    def test_missing_binary(self):
        pipe = self.make()
        pipe.cli.binary = str(self.tmp / "does-not-exist")
        with self.assertRaises(CommandFailed) as ctx:
            pipe.run()
        self.assertEqual(ctx.exception.returncode, 127)
        self.assertEqual(self.statuses()["confirm"], "failed", "a binary that never started cannot have submitted")


class TerminalConfirmation(PipelineCase):
    def test_success_requires_getTransaction_success_for_each_write(self):
        m = self.make().run()
        self.assertEqual(self.confirm_calls, [UPLOAD_TX, TX])
        for sid, tx in (("upload_gate", UPLOAD_TX), ("deploy_gate", TX)):
            step = mf.step(m, sid)
            conf = step["attempts_log"][-1]["confirmation"]
            self.assertEqual((conf["status"], conf["ledger"], step["outputs"]["tx_hash"]), ("SUCCESS", 100, tx))
            self.assertTrue((self.state / "runs" / RUN / "responses" / f"{conf['response_sha256']}.json").is_file())

    def test_exit_code_zero_without_hash_is_not_a_fact(self):
        with self.assertRaises(ReconcileRequired):
            self.make(behavior=dict(self.behavior, tx_hashes={"contract upload": "", "contract deploy": TX})).run()
        self.assertEqual(self.statuses()["upload_gate"], "unknown")
        self.assertIn("printed no transaction hash", mf.step(self.manifest(), "upload_gate")["error"]["message"])

    def test_not_found_or_transport_error_is_unknown(self):
        self.responses[UPLOAD_TX] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.make().run()
        self.assertEqual(self.statuses()["upload_gate"], "unknown")
        self.assertEqual(self.confirm_calls, [UPLOAD_TX, UPLOAD_TX], "bounded polling")

        def broken(tx):
            raise OSError("connection reset")

        second = self.make(run="r2", confirmer=broken)
        second.acknowledge_unknown = ["r1"]  # I-04: r1 still has a write of unknown outcome
        with self.assertRaises(ReconcileRequired):
            second.run()
        self.assertEqual(self.manifest("r2")["acknowledged_unknown"][0]["steps"], ["upload_gate"])

    def test_failed_in_ledger_is_failed_onchain_not_retried(self):
        from mandate_testnet.errors import TransactionFailed

        self.responses[TX] = failed(TX, 101)
        with self.assertRaises(TransactionFailed):
            self.make().run()
        step = mf.step(self.manifest(), "deploy_gate")
        self.assertEqual((step["status"], step["outputs"]), ("failed_onchain", {"tx_hash": TX, "ledger": 101}))
        with self.assertRaisesRegex(CommandFailed, "failed_onchain"):
            self.make().run(resume=True)

    def test_mismatching_or_malformed_response_is_unknown(self):
        self.responses[UPLOAD_TX] = success("ff" * 32)
        with self.assertRaises(ReconcileRequired):
            self.make().run()
        self.responses[UPLOAD_TX] = {"status": "SUCCESS", "txHash": UPLOAD_TX, "latestLedger": 9}
        second = self.make(run="r2")
        second.acknowledge_unknown = ["r1"]
        with self.assertRaises(ReconcileRequired):
            second.run()

    def test_git_refreshed_before_each_write(self):
        pipe = self.make()
        pipe.git_refresh = lambda: {"commit": GIT["commit"], "dirty": True}
        with self.assertRaisesRegex(NetworkWriteRefused, "not clean"):
            pipe.run()

    def test_default_pipeline_never_reaches_the_network(self):
        plan = test_plan()
        validate_plan(plan)
        pipe = Pipeline(plan, "x", self.cfg(environ=self.environ), self.state / "runs" / "rd", {"deployer": "mt7-deployer"},
                        GIT, stellar_bin=self.fake_stellar(self.behavior), base_env={"PATH": os.environ["PATH"]},
                        execute=True, deployer=ZERO_ACCOUNT, state_dir=self.state, sleep=lambda s: None, confirm_attempts=1)
        with self.assertRaises(ReconcileRequired):
            pipe.run()
        self.assertIn("confirmation failed", mf.step(mf.load(self.state / "runs/rd/manifest.json"), "upload_gate")["error"]["message"])


class WriteGuard(PipelineCase):
    def refused(self, pattern, **kw):
        with self.assertRaisesRegex(NetworkWriteRefused, pattern):
            self.make(**kw).run()
        self.assertNotIn("contract upload", self.cmds())

    def test_plan_lock(self):
        self.refused("phase lock", plan=test_plan(writes_allowed=False))
        self.assertEqual(self.statuses()["verify"], "succeeded")
        self.assertEqual(self.statuses()["upload_gate"], "pending")

    def test_execute_flag_required(self):
        self.refused("--execute", execute=False)

    def test_process_unlock_required(self):
        self.refused("MT7_ALLOW_NETWORK_WRITES", environ={"HOME": str(self.home)})

    def test_dirty_tree_refused(self):
        self.refused("not clean", git={"commit": GIT["commit"], "dirty": True})

    def test_unreviewed_rpc_refused(self):
        self.refused("reviewed", environ=dict(self.environ, MT7_RPC_URL="https://rpc.example.org",
                                              MT7_RPC_EXTRA_ALLOWED_HOSTS="rpc.example.org"))

    def test_incomplete_plan_refused(self):
        plan = test_plan()
        plan["contracts"]["gate"]["package"] = None
        self.refused("incomplete", plan=plan)

    def test_unconfirmed_deployer_refused(self):
        self.refused("deployer identity not confirmed", plan=self._plan_without_confirm())

    def _plan_without_confirm(self):
        plan = test_plan()
        plan["steps"][3].pop("confirms")
        return plan

    def test_deployer_mismatch_fails_confirmation(self):
        other = strkey.encode("account", bytes([9]) * 32)
        with self.assertRaises(CommandFailed):
            self.make(behavior=dict(self.behavior, address=other)).run()
        self.assertNotIn("contract upload", self.cmds())

    def test_artifact_change_before_a_write_refused(self):
        pipe = self.make()
        real = pipe._pre_write_checks

        def tamper(spec):
            self.gate.write_bytes(WASM_BYTES + b"\x01")
            return real(spec)

        pipe._pre_write_checks = tamper
        with self.assertRaisesRegex(NetworkWriteRefused, "artifacts changed"):
            pipe.run()

    def test_committed_plan_is_locked_and_blocked(self):
        """Offline rehearsal of the committed plan with the real artifact set:
        every artifact and ABI check passes, then the rebuild is blocked (I-01)."""
        import shutil

        from mandate_testnet import wasm

        shutil.copytree(INFRA / "artifacts", self.root / "infra" / "testnet" / "artifacts")
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        files = sorted((self.root / "infra/testnet/artifacts" / plan["artifact_set"]).glob("*.wasm"))
        beh = dict(self.behavior, interface_by_file={f.name: wasm.inspect_contract(f.read_bytes())["spec"] for f in files})
        plan, _ = load_plan(INFRA / "deploy-plan.json")
        with self.assertRaisesRegex(Blocked, "rebuild_wasm blocked by: I-01"):
            self.make(plan=plan, behavior=beh).run()
        done = [k for k, v in self.statuses().items() if v == "succeeded"]
        self.assertEqual(done, ["register_artifacts", "verify_artifacts", "check_expected_artifacts", "check_abi_offline",
                                "inspect_demo_identity", "inspect_mandate_gate", "inspect_executor", "inspect_rwa_token",
                                "check_interfaces"])
        self.assertEqual({" ".join(c["argv"][:2]) for c in self.calls()}, {"contract info"}, "only local commands ran")
        self.assertEqual(self.statuses()["rebuild_wasm"], "blocked")


class Interruption(PipelineCase):
    def interrupt_on(self, pipe, command):
        real = pipe.cli.run

        def run(args, **kw):
            if " ".join(args[:2]) == command:
                raise KeyboardInterrupt
            return real(args, **kw)

        pipe.cli.run = run
        return pipe

    def interrupted_deploy(self):
        with self.assertRaises(KeyboardInterrupt):
            self.interrupt_on(self.make(), "contract deploy").run()
        self.assertEqual(self.statuses()["deploy_gate"], "running")
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True)
        self.assertEqual(self.statuses()["deploy_gate"], "unknown")
        self.assertEqual(mf.step(self.manifest(), "deploy_gate")["attempts_log"][-1]["status"], "interrupted")

    def unknown_deploy_with_hash(self, tx=TX):
        """The CLI printed the hash, getTransaction kept answering NOT_FOUND."""
        self.responses[tx] = not_found()
        with self.assertRaises(ReconcileRequired):
            self.make(behavior=dict(self.behavior, tx_hashes={"contract upload": UPLOAD_TX, "contract deploy": tx})).run()
        self.assertEqual(self.statuses()["deploy_gate"], "unknown")
        self.assertEqual(mf.step(self.manifest(), "deploy_gate")["attempts_log"][-1]["tx_hash"], tx)
        del self.responses[tx]

    def test_reconcile_succeeded_needs_bound_terminal_response_and_expectations(self):
        self.unknown_deploy_with_hash()
        with self.assertRaisesRegex(ConfigError, "status SUCCESS"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID})
        with self.assertRaisesRegex(ConfigError, "status SUCCESS"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID}, response=failed(TX))
        with self.assertRaisesRegex(ConfigError, "txHash differs"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID}, response=success("cd" * 32))
        unnamed = success(TX)
        del unnamed["txHash"]
        with self.assertRaisesRegex(ConfigError, "binding not demonstrable"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID}, response=unnamed)
        with self.assertRaisesRegex(ConfigError, "expectation"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": FAKE_CONTRACT}, response=success(TX))
        with self.assertRaisesRegex(ConfigError, "inclusion ledger"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID, "ledger": "5"}, response=success(TX, 77))
        self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID}, response=success(TX, 77))
        step = mf.step(self.manifest(), "deploy_gate")
        self.assertEqual(step["outputs"]["ledger"], 77)
        res = step["attempts_log"][-1]["resolution"]
        self.assertEqual((res["attempt"], res["outcome"], res["ledger"]), (step["attempts_log"][-1]["attempt"], "succeeded", 77))
        conf = step["attempts_log"][-1]["confirmation"]
        self.assertEqual((conf["record"]["bound_by"], conf["record"]["request"]["params"]["hash"]), ("reconcile", TX))
        self.assertTrue((self.state / "runs" / RUN / "confirmations" / f"{conf['record_sha256']}.json").is_file())
        self.assertEqual(mf.validate(self.manifest(), plan=test_plan(), strict=True), [])
        self.make().run(resume=True)
        self.assertEqual(self.cmds().count("contract deploy"), 1, "deploy must never be re-sent after reconcile")
        self.assertEqual(self.statuses()["compare_gate"], "succeeded")

    def test_reconcile_failed_onchain_is_terminal_until_explicit_retry(self):
        self.unknown_deploy_with_hash()
        self.reconcile("deploy_gate", "failed_onchain", {}, response=failed(TX, 80))
        self.assertEqual(self.statuses()["deploy_gate"], "failed_onchain")
        with self.assertRaisesRegex(CommandFailed, "failed_onchain"):
            self.make().run(resume=True)
        self.make(behavior=dict(self.behavior, tx_hashes={"contract upload": UPLOAD_TX, "contract deploy": "ee" * 32})).run(
            resume=True, retry_failed=True)
        self.assertEqual(self.cmds().count("contract deploy"), 2)
        self.assertIn("retry_after_failed_onchain", [h["event"] for h in self.manifest()["history"]])

    def test_interrupted_before_the_hash_was_persisted_stays_unknown(self):
        """Interruption after sending, before the printed hash reached the manifest."""
        pipe = self.make()
        real_save = pipe.save
        calls = {"n": 0}

        def crashing_save():
            if mf.step(pipe.manifest, "deploy_gate")["status"] == "running" and \
                    mf.step(pipe.manifest, "deploy_gate")["attempts_log"][-1].get("tx_hash"):
                raise KeyboardInterrupt  # the process dies while persisting the hash
            calls["n"] += 1
            return real_save()

        pipe.save = crashing_save
        with self.assertRaises(KeyboardInterrupt):
            pipe.run()
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True)
        self.assertIsNone(mf.step(self.manifest(), "deploy_gate")["attempts_log"][-1].get("tx_hash"))
        with self.assertRaisesRegex(ConfigError, "no independent proof"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID, "tx_hash": TX}, response=success(TX))
        with self.assertRaisesRegex(ConfigError, "cannot be bound"):
            self.reconcile("deploy_gate", "failed_onchain", {}, response=failed(TX))
        with self.assertRaisesRegex(ConfigError, "cannot be bound"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found", response=not_found(999))
        with self.assertRaisesRegex(ConfigError, "no validity window"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found")
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True, retry_failed=True)
        self.assertEqual(self.cmds().count("contract deploy"), 1, "never re-sent automatically while uncertain")

    def test_reconcile_not_submitted_needs_a_pre_recorded_window_and_coverage(self):
        self.unknown_deploy_with_hash()
        with self.assertRaisesRegex(ConfigError, "no validity window recorded before submission"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found", response=not_found(900))
        m = self.manifest()  # emulate a submission path that fixed and recorded its window beforehand
        mf.step(m, "deploy_gate")["attempts_log"][-1].update(valid_from_ledger=40, valid_until_ledger=60)
        mf.save(self.manifest_path(), m)
        with self.assertRaisesRegex(ConfigError, "NOT_FOUND terminal response"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found")
        with self.assertRaisesRegex(ConfigError, "differs from the bound recorded"):
            self.reconcile("deploy_gate", "not_submitted", {"valid_until_ledger": "10"}, basis="tx_expired_not_found",
                           response=not_found(900))
        with self.assertRaisesRegex(ConfigError, "may still be included"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found", response=not_found(60))
        with self.assertRaisesRegex(ConfigError, "does not cover"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found",
                           response={"status": "NOT_FOUND", "latestLedger": 900, "oldestLedger": 41})
        self.reconcile("deploy_gate", "not_submitted", {}, basis="tx_expired_not_found", response=not_found(900))
        res = mf.step(self.manifest(), "deploy_gate")["attempts_log"][-1]["resolution"]
        self.assertEqual((res["checked_ledger"], res["valid_until_ledger"], res["tx_hash"]), (900, 60, TX))
        with self.assertRaisesRegex(CommandFailed, "explicit --retry-failed"):
            self.make().run(resume=True)
        self.make(behavior=dict(self.behavior, tx_hashes={"contract upload": UPLOAD_TX, "contract deploy": "ee" * 32})).run(
            resume=True, retry_failed=True)
        self.assertEqual(self.cmds().count("contract deploy"), 2)
        self.assertIn("retry_after_not_submitted", [h["event"] for h in self.manifest()["history"]])

    def test_never_signed_is_no_longer_a_basis(self):
        self.unknown_deploy_with_hash()
        with self.assertRaisesRegex(ConfigError, "basis"):
            self.reconcile("deploy_gate", "not_submitted", {}, basis="never_signed")
        with self.assertRaisesRegex(ConfigError, "differs from the hash printed"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID, "tx_hash": "cd" * 32}, response=success("cd" * 32))

    def test_reconcile_binds_the_current_attempt_and_refuses_reused_proofs(self):
        self.unknown_deploy_with_hash()
        self.reconcile("deploy_gate", "failed_onchain", {}, response=failed(TX, 70))
        self.responses[TX] = not_found()  # attempt 2 prints the SAME hash (duplicate envelope)
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True, retry_failed=True)
        log = mf.step(self.manifest(), "deploy_gate")["attempts_log"]
        self.assertEqual([a["attempt"] for a in log], [1, 2])
        with self.assertRaisesRegex(ConfigError, "already bound to deploy_gate attempt 1"):
            self.reconcile("deploy_gate", "failed_onchain", {}, response=failed(TX, 70))

    def test_pipeline_refuses_a_terminal_response_already_bound(self):
        """Normal path: attempt 2 receives the very response that resolved attempt 1."""
        self.unknown_deploy_with_hash()
        self.reconcile("deploy_gate", "failed_onchain", {}, response=failed(TX, 70))
        self.responses[TX] = failed(TX, 70)  # duplicate envelope, same answer
        with self.assertRaises(ReconcileRequired):
            self.make().run(resume=True, retry_failed=True)
        step = mf.step(self.manifest(), "deploy_gate")
        self.assertEqual(step["status"], "unknown")
        self.assertIn("reused proof", step["error"]["message"])
        self.assertNotIn("confirmation", step["attempts_log"][-1])

    def test_reconcile_only_unknown_steps(self):
        self.make().run()
        with self.assertRaisesRegex(ManifestError, "only unknown"):
            self.reconcile("deploy_gate", "succeeded", {"contract_id": GATE_ID}, response=success(TX))

    def test_strict_profile_refuses_unproven_success(self):
        """Codex B Phase 2 §5: succeeded writes without a terminal proof passed validate()."""
        m = self.make().run()
        self.assertEqual(mf.validate(m, plan=test_plan(), strict=True), [])
        for mutate, fragment in (
            (lambda s: s["attempts_log"][-1].pop("confirmation"), "confirmation record missing"),
            (lambda s: s["attempts_log"][-1]["confirmation"]["record"]["response"].update(ledger=101), "digest mismatch"),
            (lambda s: s["attempts_log"][-1]["confirmation"]["record"].update(attempt=9), "digest mismatch"),
            (lambda s: s["outputs"].update(tx_hash="ee" * 32), "output tx_hash"),
            (lambda s: s["outputs"].pop("ledger"), "output ledger"),
        ):
            bad = json.loads(json.dumps(m))
            mutate(mf.step(bad, "deploy_gate"))
            self.assertIn(fragment, "\n".join(mf.validate(bad, plan=test_plan(), strict=True)), fragment)
        swapped = json.loads(json.dumps(m))
        up, dep = mf.step(swapped, "upload_gate"), mf.step(swapped, "deploy_gate")
        dep["attempts_log"][-1]["confirmation"] = up["attempts_log"][-1]["confirmation"]
        self.assertIn("already bound", "\n".join(mf.validate(swapped, plan=test_plan(), strict=True)))
        mf.save(self.manifest_path(), swapped)
        with self.assertRaisesRegex(ManifestError, "already bound"):
            self.make().run(resume=True)

    def test_interrupted_read_step_is_simply_rerun(self):
        with self.assertRaises(KeyboardInterrupt):
            self.interrupt_on(self.make(), "contract fetch").run()
        self.make().run(resume=True)
        self.assertEqual(self.statuses()["compare_gate"], "succeeded")
        self.assertEqual(self.cmds().count("contract upload"), 1)

    def test_lock_held_by_live_process(self):
        run_dir = ensure_private_dir(self.state / "runs" / RUN)
        (run_dir / ".lock").write_text(str(os.getpid()))
        with self.assertRaisesRegex(ManifestError, "locked"):
            self.make().run()

    def test_one_writer_per_state_directory(self):
        ensure_private_dir(self.state)
        (self.state / ".writes.lock").write_text(str(os.getpid()))
        with self.assertRaisesRegex(ManifestError, "state directory is locked"):
            self.make(run="r2").run()

    def test_stale_lock_taken_over(self):
        run_dir = ensure_private_dir(self.state / "runs" / RUN)
        (run_dir / ".lock").write_text("999999")
        self.make().run()


class Consistency(PipelineCase):
    def setUp(self):
        super().setUp()
        with self.assertRaises(NetworkWriteRefused):
            self.make(execute=False).run()  # leaves a manifest with offline steps done

    def test_plan_changed(self):
        plan = test_plan()
        plan["steps"][1]["description"] = "edited"
        with self.assertRaisesRegex(ManifestError, "plan changed"):
            self.make(plan=plan).run(resume=True)

    def test_network_changed(self):
        m = json.loads(self.manifest_path().read_text())
        m["network"]["passphrase_sha256"] = "0" * 64
        self.manifest_path().write_text(json.dumps(m))
        with self.assertRaisesRegex(ManifestError, "network fingerprint"):
            self.make().run(resume=True)

    def test_artifact_changed_after_registration(self):
        self.gate.write_bytes(WASM_BYTES + b"\x01")
        with self.assertRaisesRegex(ManifestError, "sha256 changed"):
            self.make().run(resume=True)

    def test_commit_change_allowed_only_before_writes(self):
        other = {"commit": "f" * 40, "dirty": False}
        with self.assertRaisesRegex(ManifestError, "git commit"):
            self.make(git=other).run(resume=True)
        with self.assertRaisesRegex(NetworkWriteRefused, "commit differs"):
            self.make(git=other).run(resume=True, allow_commit_change=True)  # offline steps only; writes refused
        m = self.manifest()
        mf.step(m, "upload_gate")["status"] = "unknown"
        mf.step(m, "upload_gate")["attempts_log"] = [{"attempt": 1, "started_at": mf.now(), "status": "unknown"}]
        self.assertIn("commit change refused", "\n".join(mf.validate(m, git_commit="f" * 40, allow_commit_change=True)))

    def test_deployer_change_on_resume_refused(self):
        with self.assertRaisesRegex(ManifestError, "deployer address differs"):
            self.make(deployer=strkey.encode("account", bytes([9]) * 32)).run(resume=True)

    def test_binary_change_on_resume_refused(self):
        m = self.manifest()
        m["toolchain"]["stellar_bin_sha256"] = "0" * 64
        mf.save(self.manifest_path(), m)
        with self.assertRaisesRegex(ManifestError, "binary changed"):
            self.make().run(resume=True)

    def test_recorded_output_rechecked_on_resume(self):
        m = self.manifest()
        mf.step(m, "confirm")["outputs"]["address"] = strkey.encode("account", bytes([9]) * 32)
        mf.save(self.manifest_path(), m)
        with self.assertRaisesRegex(ManifestError, "no longer matches"):
            self.make().run(resume=True)

    def test_manifest_dependencies_and_modes_compared_with_plan(self):
        m = self.manifest()
        mf.step(m, "upload_gate")["network"] = "read"
        mf.step(m, "deploy_gate")["depends_on"] = ["upload_gate"]
        text = "\n".join(mf.validate(m, plan=test_plan()))
        self.assertIn("upload_gate: kind/network differ", text)
        self.assertIn("deploy_gate: dependencies differ", text)

    def test_run_directory_binding(self):
        self.assertIn("run_id does not match", "\n".join(mf.validate(self.manifest(), run_id="other")))

    def test_truncated_manifest(self):
        self.manifest_path().write_text(self.manifest_path().read_text()[:50])
        with self.assertRaisesRegex(ManifestError, "truncated"):
            self.make().run(resume=True)

    def test_hand_edited_inconsistencies_detected(self):
        m = self.manifest()
        s = mf.step(m, "deploy_gate")
        s.update(status="succeeded", finished_at=mf.now(), outputs={"contract_id": "C" + "A" * 55})
        m["contracts"] = {"a": {"contract_id": FAKE_CONTRACT}, "b": {"contract_id": FAKE_CONTRACT}}
        text = "\n".join(mf.validate(m, plan=test_plan()))
        self.assertIn("dependency upload_gate is pending", text)
        self.assertIn("not a valid contract strkey", text)
        self.assertIn("same contract id", text)
        self.assertIn("roles not in the plan", text)

    def test_unknown_without_attempt_record_detected(self):
        m = self.manifest()
        mf.step(m, "upload_gate")["status"] = "unknown"
        self.assertIn("without an attempt record", "\n".join(mf.validate(m)))

    def test_precomputed_id_mismatch_detected(self):
        m = self.manifest()
        m["contracts"] = {"gate": {"contract_id": FAKE_CONTRACT, "expected_contract_id": FAKE_CONTRACT_2}}
        self.assertIn("differs from precomputed", "\n".join(mf.validate(m)))

    def test_secret_never_persisted(self):
        m = self.manifest()
        m["steps"][0]["outputs"]["note"] = FAKE_SEED_SHAPE
        with self.assertRaisesRegex(ManifestError, "sensitive"):
            mf.save(self.manifest_path(), m)
        self.assertNotIn(FAKE_SEED_SHAPE, self.manifest_path().read_text())
        self.assertEqual(os.stat(self.manifest_path()).st_mode & 0o077, 0, "manifest is owner-only")


class InterfaceCheck(unittest.TestCase):
    def test_constructor_inputs_found_in_json_stream(self):
        stream = "\n".join([json.dumps({"function_v0": {"name": "execute", "inputs": [{"name": "id"}]}}),
                            json.dumps({"function_v0": {"name": "__constructor", "inputs": [{"name": "gate", "type_": "address"}]}})])
        self.assertEqual(constructor_inputs(stream), ["gate"])
        self.assertIsNone(constructor_inputs(json.dumps([{"function_v0": {"name": "f", "inputs": []}}])))
        with self.assertRaises(ArtifactError):
            constructor_inputs("not json\nat all")


if __name__ == "__main__":
    unittest.main()
