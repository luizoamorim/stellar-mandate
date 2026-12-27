"""Scenario specification vs. reference model (complete vectors) and the
frontend feed mandate.testnet.feed/v1 (R1, P0-05 / P1-01)."""

import copy
import json
import unittest

from _support import INFRA, TempRepo

import fixtures_gen as fx
from mandate_testnet import evidence as ev
from mandate_testnet import scenarios as scn
from mandate_testnet.errors import EvidenceError

# Independent vectors recomputed by the reviewer (Codex B, section 7):
# holder balance, sum of recipients, allowance, Nova spent, Ember spent, Nova seq, Ember seq.
REVIEW_VECTORS = {
    "A": [900, 100, 0],
    "B": [800, 200, 200, 100, 100, 2, 2],
    "C": [850, 150, 250, 100, 50, 2, 1],
    "D": [950, 50, 350, 0, 50, 0, 1],
    "E": [750, 250, 150, 200, 50, 4, 1],
    "F": [900, 100, 300, 100, 0, 2, 0],
    "G": [750, 250, 150, 200, 50, 4, 1],
}


class Scenarios(unittest.TestCase):
    def setUp(self):
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")

    def scenario(self, sid):
        return next(s for s in self.spec["scenarios"] if s["id"] == sid)

    def final(self, sid):
        return scn.run_scenario(self.spec, self.scenario(sid))["final"]

    def test_committed_spec_is_consistent(self):
        self.assertEqual(scn.check_spec(self.spec), [])
        self.assertEqual([s["id"] for s in self.spec["scenarios"]], list("ABCDEFG"))
        self.assertIn("test_scenarios_feed.py", self.spec["_comment"])

    def test_reviewer_vectors_are_reproduced(self):
        for sid, vector in REVIEW_VECTORS.items():
            f = self.final(sid)
            got = [f["holder_balance"], sum(f["recipients"].values()), f["allowance"]]
            if "mandates" in f:
                m = [f["mandates"]["M-01"], f["mandates"]["M-02"]]
                got += [m[0]["consumed"], m[1]["consumed"], m[0]["sequence"], m[1]["sequence"]]
            self.assertEqual(got, vector, sid)
            self.assertEqual(f["holder_balance"] + sum(f["recipients"].values()), 1000, f"{sid} conserves supply")
            if sid != "A":
                self.assertEqual(f["allowance"] + sum(f["recipients"].values()), 400, f"{sid} allowance + transferred")

    def test_expected_final_states_each_recipient_and_mandate(self):
        for sc in self.spec["scenarios"]:
            ef = sc["expected_final"]
            self.assertEqual(ef, scn.normalize(self.final(sc["id"])), sc["id"])
            self.assertTrue(all(isinstance(v, str) for v in ef["recipients"].values()))
            self.assertIsInstance(ef["holder_balance"], str)
        self.assertEqual(self.scenario("C")["expected_final"]["recipients"], {"atlas_fund": "150"})

    def test_reference_parameters_and_results(self):
        p = self.spec["parameters"]
        self.assertEqual((p["initial_holder_balance"], p["shared_allowance"], p["mandate_cap"], p["transfer_amount"]),
                         ("1000", "400", "200", "50"))
        ref = self.spec["reference_results"]
        self.assertEqual((ref["control"]["holder_balance"], ref["control"]["allowance"]), ("800", "200"))
        self.assertEqual((ref["revoked"]["holder_balance"], ref["revoked"]["allowance"]), ("850", "250"))

    def test_baseline_shows_collateral_denial(self):
        a = self.scenario("A")
        trace = scn.run_scenario(self.spec, a)["trace"]
        self.assertFalse(a["gated"])
        self.assertEqual(trace[-1]["violations"], ["allowance_insufficient"])
        self.assertEqual(a["steps"][-1]["actor"], "nova")

    def test_presigned_order_rejected_even_with_valid_sequence(self):
        trace = scn.run_scenario(self.spec, self.scenario("D"))["trace"]
        self.assertEqual([t["result"] for t in trace[3:]], ["rejected"] * 3)
        self.assertTrue(all(t["violations"] == ["mandate_revoked"] for t in trace[3:]))
        self.assertEqual(trace[3]["operation"]["sequence"], 1, "the order carries the sequence signed at step 2")
        self.assertIn("NEW transaction envelope", self.scenario("D")["steps"][4]["note"])
        self.assertEqual(self.scenario("D")["steps"][3]["after"], [2, 3])

    def test_presign_is_offchain_only(self):
        spec = copy.deepcopy(self.spec)
        spec["scenarios"][1]["steps"][2]["expect"] = "accepted"
        self.assertIn("signed_offchain is the expectation of off-chain preparation only", "\n".join(scn.check_spec(spec)))

    def test_checker_detects_wrong_expectations(self):
        spec = copy.deepcopy(self.spec)
        spec["scenarios"][2]["expected_final"]["holder_balance"] = "800"
        spec["scenarios"][2]["expected_final"]["recipients"]["vega_fund"] = "0"
        spec["scenarios"][6]["steps"][4]["reason"] = "allowance_insufficient"
        spec["scenarios"][5]["steps"][2]["expect"] = "accepted"
        del spec["scenarios"][1]["expected_final"]["mandates"]
        problems = "\n".join(scn.check_spec(spec))
        self.assertIn("C: final holder_balance expected '800'", problems)
        self.assertIn("C: final recipients.vega_fund", problems)
        self.assertIn("G.5: expected sole violation allowance_insufficient", problems)
        self.assertIn("F.3: expected accepted", problems)
        self.assertIn("B: expected_final must state the complete vector", problems)

    def test_ambiguous_rejection_detected(self):
        spec = copy.deepcopy(self.spec)
        spec["scenarios"][3]["steps"][5]["recipient"] = "vega_fund"
        self.assertIn("sole violation", "\n".join(scn.check_spec(spec)))

    def test_rejections_are_atomic_in_model(self):
        for sc in self.spec["scenarios"]:
            for t in scn.run_scenario(self.spec, sc)["trace"]:
                if t["result"] == "rejected":
                    self.assertEqual(t["before"], t["after"], f"{sc['id']}.{t['n']}")


class Feed(TempRepo):
    def setUp(self):
        super().setUp()
        self.spec = scn.load_spec(INFRA / "scenarios.v1.json")
        self.identities = json.loads((INFRA / "identities.json").read_text())
        self.plan = json.loads((INFRA / "deploy-plan.json").read_text())
        self.docs = list(fx.evidence_docs().values()) + [fx.revoke_doc()]

    def build(self, docs=None, manifests=None, allow=True):
        docs = self.docs if docs is None else docs
        manifests = [fx.fixture_manifest(self.plan)] if manifests is None else manifests
        return ev.build_feed(self.spec, docs, self.identities, manifests, self.plan, fx.EXPLORER,
                             allow_fixtures=allow, generated_at=fx.STAMP)

    def scenario(self, feed, sid):
        return next(s for s in feed["scenarios"] if s["id"] == sid)

    def test_empty_feed_is_valid_and_claims_nothing(self):
        feed = self.build(docs=[], manifests=[])
        self.assertEqual(ev.validate_feed(feed), [])
        self.assertEqual(feed["feed_kind"], "empty")
        self.assertEqual({s["status"] for s in feed["scenarios"]}, {"no_evidence"})
        self.assertFalse(feed["provenance_summary"]["contains_network_evidence"])
        self.assertEqual(feed["deployments"], [])
        self.assertTrue(all(a["address"] is None for a in feed["actors"]))
        self.assertTrue(all(st["observed"] is None and not st["evidence"] for s in feed["scenarios"] for st in s["steps"]))

    def test_fixture_feed_facts(self):
        feed = self.build()
        c = self.scenario(feed, "C")
        self.assertEqual(c["status"], "pending")
        self.assertEqual(c["coverage"], {"executable_steps": 5, "executable_with_evidence": 5, "offchain_steps": 1,
                                         "offchain_with_evidence": 1, "onchain_steps": 3})
        self.assertEqual(c["expectation"], {"matched": 5, "mismatched": 0, "unevaluated": 1})
        steps = {s["n"]: s for s in c["steps"]}
        self.assertFalse(steps[3]["executable"])
        self.assertEqual(steps[3]["observed"]["result"], "signed_offchain")
        self.assertIsNone(steps[3]["evidence"][0]["tx_hash"], "off-chain preparation carries no transaction")
        self.assertTrue(steps[5]["ordering_verified"])
        self.assertTrue(steps[5]["order_binding_verified"])
        self.assertEqual(steps[6]["observed"]["evidence_class"], "network_simulation", "latest attempt wins")
        self.assertEqual([e["attempt"] for e in steps[6]["evidence"]], [2, 1])
        self.assertIsNone(steps[2]["observed"]["matches_expectation"], "pending is unevaluated, not a mismatch")
        self.assertEqual(feed["deployments"][0]["status"], "verified")
        self.assertEqual(c["isolation"], "dedicated_run")
        self.assertTrue(feed["provenance_summary"]["contains_fixtures"])

    def test_reviewer_repro_wrong_association_refused(self):
        """Codex B P0-05 case 1: Ember's submit_presigned evidence attached to B.1 (Nova)."""
        d = copy.deepcopy(fx.evidence_docs()["evidence.transaction_failed.fixture.json"])
        d["scenario"] = {"id": "B", "step": 1}
        with self.assertRaisesRegex(EvidenceError, "does not match step operation agent_transfer"):
            self.build(docs=[d])

    def test_reviewer_repro_contradictory_feed_refused(self):
        """Codex B P0-05 case 2: simulation marked rejected, tx fields kept, scenario on_chain."""
        feed = self.build()
        c = self.scenario(feed, "C")
        entry = next(st for st in c["steps"] if st["n"] == 5)["evidence"][0]
        entry.update(evidence_class="network_simulation", result="rejected")
        c["status"] = "on_chain"
        problems = "\n".join(ev.validate_feed(feed, allow_fixtures=True))
        self.assertIn("network_simulation must not carry tx_hash", problems)
        self.assertIn("status is not derived from its steps", problems)
        self.assertIn("observed is not the strongest latest evidence", problems)
        self.assertIn("provenance_summary is not derived", problems)

    def test_every_derived_field_is_rechecked(self):
        for mutate, fragment in (
            (lambda f: f["provenance_summary"].update(evidence_count=1), "provenance_summary"),
            (lambda f: self.scenario(f, "C")["coverage"].update(onchain_steps=5), "coverage is not derived"),
            (lambda f: self.scenario(f, "C")["steps"][0]["evidence"][0].update(matches_expectation=False), "matches_expectation"),
            (lambda f: self.scenario(f, "C")["steps"][4].update(ordering_verified=False), "ordering_verified"),
            (lambda f: self.scenario(f, "C")["steps"][0]["evidence"][0].update(actor="ember"), "not the step actor"),
            (lambda f: self.scenario(f, "C")["steps"][0]["evidence"][0].update(explorer_url="https://stellar.expert/explorer/testnet/tx/" + "0" * 64), "canonical link"),
            (lambda f: f.update(feed_kind="real"), "feed_kind must be fixture"),
            (lambda f: f["deployments"][0].update(status="not_deployed"), "contradicts its contracts"),
            (lambda f: f["deployments"][0].update(status="partial"), "is not verified"),
            (lambda f: self.scenario(f, "C").update(extra=1), "unexpected property"),
        ):
            feed = self.build()
            mutate(feed)
            problems = "\n".join(ev.validate_feed(feed, allow_fixtures=True))
            self.assertIn(fragment, problems, fragment)

    def test_fixtures_refused_unless_allowed(self):
        with self.assertRaisesRegex(EvidenceError, "fixture evidence refused"):
            self.build(allow=False)
        self.assertTrue(ev.validate_feed(self.build()))

    def test_orphan_and_duplicate_evidence_refused(self):
        d = copy.deepcopy(self.docs[0])
        d["scenario"] = None
        with self.assertRaisesRegex(EvidenceError, "orphan"):
            self.build(docs=[d])
        twin = copy.deepcopy(self.docs[0])
        twin["evidence_id"] = "FIXTURE-twin"
        with self.assertRaisesRegex(EvidenceError, "same step, attempt and class"):
            self.build(docs=[self.docs[0], twin])

    def test_network_evidence_needs_a_verified_matching_deployment(self):
        with self.assertRaisesRegex(EvidenceError, "no deployment manifest"):
            self.build(manifests=[])
        m = fx.fixture_manifest(self.plan)
        for s in m["steps"]:
            if s["id"].startswith(("verify_gate", "verify_token", "verify_identity", "prove_executor")):
                s.update(status="pending", attempts=0, attempts_log=[], outputs={}, started_at=None, finished_at=None)
        with self.assertRaisesRegex(EvidenceError, "deployed_unverified, not verified"):
            self.build(manifests=[m])
        other = fx.fixture_manifest(self.plan, namespace="v2-fixture-alt")  # same run id, other instances
        with self.assertRaisesRegex(EvidenceError, "differs from the run manifest"):
            self.build(manifests=[other])
        broken = fx.fixture_manifest(self.plan)
        broken["steps"][0]["depends_on"] = ["nothing"]
        with self.assertRaisesRegex(EvidenceError, "manifest inconsistent"):
            self.build(manifests=[broken])

    def test_one_run_per_scenario(self):
        d = copy.deepcopy(self.docs[1])
        d["provenance"]["run_id"] = "fixture-run-x"
        m2 = fx.fixture_manifest(self.plan, "fixture-run-x")
        d["deployment"] = fx.deployment(run_id="fixture-run-x")
        with self.assertRaisesRegex(EvidenceError, "more than one run"):
            self.build(manifests=[fx.fixture_manifest(self.plan), m2], docs=self.docs[:1] + [d])

    def test_ordering_contradiction_is_visible(self):
        docs = copy.deepcopy(self.docs)
        revoke = next(d for d in docs if d["operation"]["kind"] == "revoke_mandate")
        revoke["transaction"]["ledger"] = revoke["transaction"]["confirmation"]["ledger"] = 2000
        feed = self.build(docs=docs)
        step5 = next(s for s in self.scenario(feed, "C")["steps"] if s["n"] == 5)
        self.assertFalse(step5["ordering_verified"], "a revocation after the submission cannot explain the rejection")

    def test_state_mismatch_with_model_is_flagged_not_hidden(self):
        docs = copy.deepcopy(self.docs)
        first = next(d for d in docs if d["evidence_id"] == "FIXTURE-C-1-nova-success")
        first["state"]["before"]["holder_balance"] = "1100"
        first["state"]["after"]["holder_balance"] = "1050"
        feed = self.build(docs=docs)
        entry = self.scenario(feed, "C")["steps"][0]["evidence"][0]
        self.assertFalse(entry["state_matches_model"])
        self.assertTrue(entry["matches_expectation"])

    def test_evidence_dir_refuses_fixtures_and_duplicates(self):
        d = self.tmp / "evidence"
        d.mkdir()
        (d / "a.json").write_text(json.dumps(self.docs[0]))
        with self.assertRaises(EvidenceError):
            ev.load_evidence_dir(d, allow_fixtures=False)
        self.assertEqual(len(ev.load_evidence_dir(d, allow_fixtures=True)), 1)
        (d / "b.json").write_text(json.dumps(self.docs[0]))
        with self.assertRaisesRegex(EvidenceError, "duplicate"):
            ev.load_evidence_dir(d, allow_fixtures=True)
        (d / "c.json").write_text("{")
        with self.assertRaisesRegex(EvidenceError, "invalid JSON"):
            ev.load_evidence_dir(d, allow_fixtures=True)


if __name__ == "__main__":
    unittest.main()
