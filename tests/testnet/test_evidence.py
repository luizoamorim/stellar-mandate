"""Evidence classes (simulation, off-chain preparation, submission, pending,
ledger confirmation), correspondence with the scenario, sanitization and
schema parity (R1, P0-04 / P1-01).

All documents here are synthetic (fixtures_gen) and never written to an
evidence directory.
"""

import copy
import json
import unittest

from _support import FAKE_SEED_SHAPE, INFRA

import fixtures_gen as fx
from mandate_testnet import evidence as ev
from mandate_testnet import scenarios as scn
from mandate_testnet import schemas
from mandate_testnet.jsonschema_lite import unsupported_keywords
from mandate_testnet.sanitize import REDACTED, find_sensitive, sanitize_obj, sanitize_text

DOCS = fx.evidence_docs()
MODELS = ev.model_steps(scn.load_spec(INFRA / "scenarios.v1.json"))


def doc(cls):
    name = {"transaction_succeeded": "evidence.transaction_succeeded.fixture.json",
            "transaction_failed": "evidence.transaction_failed.fixture.json",
            "network_simulation": "evidence.network_simulation.fixture.json",
            "local_simulation": "evidence.local_simulation.fixture.json",
            "pending_or_unknown": "evidence.pending_or_unknown.fixture.json",
            "submission_rejected": "evidence.submission_rejected.fixture.json",
            "offchain_authorization": "evidence.offchain_authorization.fixture.json"}[cls]
    return copy.deepcopy(DOCS[name])


def base():
    return doc("transaction_succeeded")


def as_local(d=None):
    return doc("local_simulation")


def as_rejected(d=None):
    return doc("transaction_failed")


class Case(unittest.TestCase):
    def ok(self, d):
        self.assertEqual(ev.validate_evidence(d, allow_fixtures=True), [])

    def bad(self, d, fragment, **kw):
        problems = ev.validate_evidence(d, allow_fixtures=True, **kw)
        self.assertTrue(any(fragment in p for p in problems), problems)


class Classes(Case):
    def test_every_class_has_a_valid_example(self):
        for cls in ev.CLASSES:
            self.ok(doc(cls))
            self.assertEqual(ev.correspondence_problems(doc(cls), MODELS), [], cls)

    def test_reviewer_repro_simulation_with_inclusion_ledger_refused(self):
        """Codex B P0-04: adding only transaction.ledger=120 to a simulation was accepted."""
        d = doc("network_simulation")
        d["transaction"] = {"ledger": 120}
        self.assertTrue(ev.validate_evidence(d, allow_fixtures=True))
        d = doc("network_simulation")
        d["transaction"] = {"hash": "ab" * 32, "ledger": 120, "confirmation": {
            "method": "rpc:getTransaction", "status": "SUCCESS", "ledger": 120, "response_sha256": "cd" * 32}}
        self.bad(d, "must not carry a transaction object")
        d["evidence_class"] = "transaction_failed"
        self.bad(d, "transaction_failed requires outcome.result")

    def test_local_simulation_cannot_look_like_network_evidence(self):
        d = as_local()
        d["transaction"] = base()["transaction"]
        self.bad(d, "must not carry a transaction object")
        d = as_local()
        d["links"] = base()["links"]
        self.bad(d, "must not carry explorer links")
        d = as_local()
        d["network"]["name"] = "testnet"
        self.bad(d, "network.name 'local'")
        d = as_local()
        d["state"]["observed_via"] = "contract_read"
        self.bad(d, "observed_via")

    def test_simulation_cannot_claim_submission_or_link(self):
        d = doc("network_simulation")
        d["submission"] = doc("pending_or_unknown")["submission"]
        self.bad(d, "must not carry a submission record")
        d = doc("network_simulation")
        d["links"] = base()["links"]
        self.bad(d, "must not link to a transaction")
        d = doc("network_simulation")
        d["simulation"] = {}
        self.bad(d, "latest_ledger")

    def test_pending_separates_acknowledged_from_uncertain(self):
        d = doc("pending_or_unknown")
        d["submission"]["tx_hash"] = None
        self.bad(d, "submitted_unconfirmed requires submission.tx_hash")
        d = doc("pending_or_unknown")
        d["submission"].update(status="submission_uncertain", rpc_status="timeout", tx_hash=None)
        self.ok(d)
        d["submission"]["rpc_status"] = "PENDING"
        self.bad(d, "rpc_status for submission_uncertain")
        d = doc("pending_or_unknown")
        del d["submission"]
        self.bad(d, "requires a submission record")

    def test_pending_cannot_claim_inclusion_link_or_after_state(self):
        d = doc("pending_or_unknown")
        d["transaction"] = base()["transaction"]
        self.bad(d, "must not carry a transaction object")
        d = doc("pending_or_unknown")
        d["links"] = ev.explorer_links(fx.EXPLORER, d["submission"]["tx_hash"])
        self.bad(d, "must not link to a transaction")
        d = doc("pending_or_unknown")
        d["state"]["after"] = d["state"]["before"]
        self.bad(d, "cannot report a state after")
        d = doc("pending_or_unknown")
        d["outcome"]["result"] = "accepted"
        self.bad(d, "pending_or_unknown requires outcome.result")

    def test_submission_rejected_is_not_a_ledger_failure(self):
        d = doc("submission_rejected")
        d["outcome"]["rejection"].update(category="mandate_revoked")
        self.bad(d, "needs evidence of its cause")
        d = doc("submission_rejected")
        d["outcome"]["rejection"]["layer"] = "contract"
        self.bad(d, "rejection.layer for submission_rejected")
        d = doc("submission_rejected")
        d["submission"]["rpc_status"] = "PENDING"
        self.bad(d, "rpc_status for rejected_before_inclusion")
        d = doc("submission_rejected")
        d["evidence_class"] = "transaction_failed"
        self.bad(d, "requires transaction.hash")

    def test_transaction_classes_need_terminal_confirmation(self):
        d = base()
        del d["transaction"]["confirmation"]
        self.bad(d, "schema")
        d = base()
        d["transaction"]["confirmation"]["status"] = "FAILED"
        self.bad(d, "terminal confirmation status SUCCESS")
        d = base()
        d["transaction"]["confirmation"]["ledger"] = 5
        self.bad(d, "confirmation.ledger must equal")
        d = base()
        d["transaction"]["confirmation"]["method"] = "cli:stderr"
        self.bad(d, "confirmation.method")
        d = base()
        d["links"] = ev.explorer_links(fx.EXPLORER, "cd" * 32)
        self.bad(d, "explorer_tx link to transaction.hash")

    def test_offchain_preparation_is_not_an_execution(self):
        d = doc("offchain_authorization")
        del d["offchain_order"]["signature_expiration_ledger"]
        self.bad(d, "signature_expiration_ledger")
        d = doc("offchain_authorization")
        d["outcome"]["result"] = "accepted"
        self.bad(d, "signed_offchain is the result of presign_order only")
        d = base()
        d["outcome"]["result"] = "signed_offchain"
        self.bad(d, "transaction_succeeded requires outcome.result")
        d = doc("offchain_authorization")
        d["links"] = base()["links"]
        self.bad(d, "must not link to a transaction")

    def test_class_and_result_must_agree(self):
        d = base()
        d["outcome"] = {"result": "rejected", "rejection": {"category": "cap_exceeded", "layer": "contract", "basis": "none"}}
        self.bad(d, "transaction_succeeded requires outcome.result")

    def test_rejection_needs_supported_cause(self):
        d = as_rejected()
        d["outcome"]["rejection"]["basis"] = "none"
        self.bad(d, "needs evidence of its cause")
        d["outcome"]["rejection"]["category"] = "inconclusive"
        self.ok(d)
        d = as_rejected()
        d["outcome"]["rejection"]["contract_error"] = None
        self.bad(d, "contract_error_code basis requires contract_error")
        d = as_rejected()
        d["outcome"]["rejection"]["basis"] = "reference_model"
        self.bad(d, "reference-model basis is only valid for local_simulation")
        d = as_rejected()
        self.bad(d, "maps to cap_exceeded", error_map={"mandate_gate": {"10": "cap_exceeded"}})
        self.bad(d, "not in the typed-error map", error_map={"mandate_gate": {}})
        self.assertEqual(ev.validate_evidence(d, allow_fixtures=True, error_map=fx.ERROR_MAP), [],
                         "GateError::Revoked (#10) maps to mandate_revoked in the TASK-004 map")

    def test_rejection_leaves_state_unchanged(self):
        d = as_rejected()
        d["state"]["after"]["holder_balance"] = "850"
        self.bad(d, "unchanged")
        d = base()
        d["outcome"]["rejection"] = {"category": "cap_exceeded", "layer": "contract", "basis": "none"}
        self.bad(d, "only rejected outcomes")

    def test_accepted_transfer_arithmetic(self):
        for path, value, fragment in ((("allowance",), "260", "allowance delta"),
                                      (("mandate", "sequence"), 3, "sequence must advance"),
                                      (("mandate", "consumed"), "90", "consumption delta"),
                                      (("recipients", "atlas_fund"), "60", "recipient balance delta")):
            d = base()
            target = d["state"]["after"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            self.bad(d, fragment)
        d = base()
        d["state"]["after"]["mandate"]["id"] = "M-02"
        self.bad(d, "same mandate")

    def test_amounts_are_strings(self):
        d = base()
        d["operation"]["amount"] = 50
        self.bad(d, "schema")
        d = base()
        d["state"]["before"]["holder_balance"] = 900.0
        self.bad(d, "schema")

    def test_wrong_network_and_missing_protocol(self):
        d = base()
        d["network"]["passphrase_sha256"] = "0" * 64
        self.bad(d, "identify Testnet")
        d = base()
        d["network"]["protocol_version"] = None
        self.bad(d, "protocol_version")

    def test_links_must_be_canonical_testnet(self):
        d = base()
        d["links"][0]["url"] = d["links"][0]["url"].replace("/testnet/", "/public/")
        self.bad(d, "canonical")
        d = base()
        d["links"][0]["url"] = "https://evil.example/explorer/testnet/tx/" + d["transaction"]["hash"]
        self.bad(d, "canonical")
        d = base()
        d["links"][0]["url"] += "?x=1"
        self.bad(d, "canonical")
        d = base()
        d["links"][1]["kind"] = "explorer_tx"
        self.bad(d, "canonical")
        d = base()
        d["links"][1]["subject"] = d["links"][1]["subject"][:-1]
        self.bad(d, "subject must be exactly")
        d = base()
        d["links"].append(ev.explorer_links(fx.EXPLORER, None, {"x": fx.contract_ids("fixture-other")["executor"]})[0])
        self.bad(d, "contract link must reference")

    def test_fixture_and_real_markers(self):
        problems = ev.validate_evidence(base())
        self.assertTrue(any("fixture evidence refused" in p for p in problems))
        d = base()
        d["fixture"] = False
        self.bad(d, "FIXTURE- exactly when fixture=true")
        d["evidence_id"] = "C-1-nova-success"
        self.bad(d, "all-zero commit")
        d["provenance"].update(git_commit="1" * 40, git_dirty=True)
        self.bad(d, "clean git tree")
        d = base()
        d["provenance"]["run_id"] = "r1"
        self.bad(d, "run_id starting with 'fixture'")
        d = base()
        del d["fixture"]
        self.assertTrue(any("missing fixture" in p for p in ev.validate_evidence(d)))

    def test_invalid_ids_and_unknown_fields(self):
        d = base()
        d["deployment"]["contracts"]["executor"]["contract_id"] = "C" + "A" * 55
        self.bad(d, "contract_id invalid")
        d = base()
        d["provenance"]["git_commit"] = "HEAD"
        self.bad(d, "schema")
        d = base()
        d["inclusion_ledger"] = 5
        self.bad(d, "unexpected property")

    def test_unsanitized_document_refused(self):
        d = base()
        d["sanitization"]["applied"] = False
        self.bad(d, "sanitization.applied")
        d = base()
        d["outcome"]["note"] = "signed with " + FAKE_SEED_SHAPE
        self.bad(d, "sensitive data")


class Correspondence(Case):
    def problems(self, d):
        return "\n".join(ev.correspondence_problems(d, MODELS))

    def test_each_field_must_match_the_step(self):
        for field, value in (("actor", "ember"), ("amount", "60"), ("recipient", "vega_fund"),
                             ("mandate_id", "M-02"), ("sequence", 3), ("contract_role", "rwa_token")):
            d = base()
            d["operation"][field] = value
            self.assertIn(f"operation.{field}", self.problems(d), field)

    def test_wrong_operation_or_missing_step(self):
        d = base()
        d["scenario"]["step"] = 3
        self.assertIn("does not match step operation presign_order", self.problems(d))
        d["scenario"]["step"] = 99
        self.assertIn("does not exist", self.problems(d))

    def test_submit_presigned_must_carry_the_order_signer(self):
        d = as_rejected()
        d["operation"]["actor"] = "nova"
        self.assertIn("operation.actor", self.problems(d))
        d = as_rejected()
        d["operation"]["sequence"] = 0
        self.assertIn("operation.sequence", self.problems(d))

    def test_presign_order_fields_match(self):
        d = doc("offchain_authorization")
        d["offchain_order"]["sequence"] = 0
        d["operation"]["sequence"] = 1
        self.assertIn("offchain_order", self.problems(d))


class Sanitizer(unittest.TestCase):
    CASES = {
        "seed": ("key " + FAKE_SEED_SHAPE, FAKE_SEED_SHAPE),
        "userinfo": ("https://alice:pw@rpc.example/x", "alice:pw"),
        "query": ("https://rpc.example/?api_key=abc123&x=1", "abc123"),
        "header": ("X-API-Key: k-999", "k-999"),
        "bearer": ("Authorization: Bearer tok.en", "tok.en"),
        "home": ("/Users/somebody/project/file", "somebody"),
        "linux_home": ("/home/somebody/x", "somebody"),
        "labelled": ("secret_key=xyz123", "xyz123"),
        "mnemonic_label": ("mnemonic: " + " ".join(["abandon"] * 11 + ["about"]), "abandon abandon"),
    }

    def test_each_pattern_redacted(self):
        for name, (text, secret) in self.CASES.items():
            clean, count = sanitize_text(text)
            self.assertNotIn(secret, clean, name)
            self.assertGreaterEqual(count, 1, name)

    def test_bare_mnemonic_value(self):
        self.assertEqual(sanitize_text(" ".join(["zoo"] * 24))[0], REDACTED)

    def test_public_identifiers_preserved(self):
        tx = "ab" * 32
        for text in (tx, fx.contract_ids()["executor"], fx.ZERO_ACCOUNT, "Test SDF Network ; September 2015",
                     "https://stellar.expert/explorer/testnet/tx/" + tx, "Ember order rejected: mandate revoked by holder"):
            self.assertEqual(sanitize_text(text), (text, 0), text)

    def test_sensitive_keys_and_idempotence(self):
        d = {"a": {"secret_key": "x", "rpc_headers": "X-API-Key: y", "network_passphrase": "Test SDF Network ; September 2015"},
             "l": ["Authorization: Bearer z"]}
        clean, count = sanitize_obj(d)
        self.assertEqual(count, 3)
        self.assertEqual(clean["a"]["network_passphrase"], "Test SDF Network ; September 2015")
        self.assertEqual(find_sensitive(clean), [])
        self.assertEqual(sanitize_obj(clean), (clean, 0))

    def test_sanitize_evidence_makes_document_valid(self):
        d = base()
        d["outcome"]["note"] = "rpc https://u:p@x.example/ " + FAKE_SEED_SHAPE
        d["sanitization"] = {"applied": False, "version": 1}
        clean = ev.sanitize_evidence(d)
        self.assertEqual(ev.validate_evidence(clean, allow_fixtures=True), [])
        self.assertEqual(clean["sanitization"]["redactions"], 2)
        self.assertEqual(clean["transaction"]["hash"], d["transaction"]["hash"])


class SchemaParity(unittest.TestCase):
    def test_committed_schemas_are_generated_from_code(self):
        self.assertEqual(schemas.drift(INFRA / "schema"), {n: False for n in schemas.SCHEMAS})
        for name, build in schemas.SCHEMAS.items():
            self.assertEqual(unsupported_keywords(build()), [], name)

    def test_enums_match_code(self):
        props = schemas.evidence_schema()["properties"]
        self.assertEqual(props["evidence_class"]["enum"], list(ev.CLASSES))
        self.assertEqual(props["operation"]["properties"]["kind"]["enum"], list(ev.OPERATIONS))
        self.assertEqual(props["outcome"]["properties"]["result"]["enum"], list(ev.RESULTS))
        rejection = props["outcome"]["properties"]["rejection"]["anyOf"][0]
        self.assertEqual(rejection["properties"]["category"]["enum"], list(scn.REJECTION_CATEGORIES))
        self.assertEqual(props["schema_version"]["const"], ev.EVIDENCE_SCHEMA)
        self.assertEqual(schemas.feed_schema()["properties"]["schema_version"]["const"], ev.FEED_SCHEMA)


class CommittedExamples(unittest.TestCase):
    def test_examples_equal_the_generator(self):
        ex = INFRA / "examples"
        committed = {str(p.relative_to(ex)): p.read_text() for p in sorted(list(ex.glob("*.json")) + list(ex.glob("responses/*.json")))}
        self.assertEqual(committed, fx.rendered(), "run: python3 tests/testnet/fixtures_gen.py --write")

    def test_examples_are_clearly_synthetic(self):
        for path in sorted((INFRA / "examples").glob("*.json")):
            d = json.loads(path.read_text())
            if d.get("schema_version") == ev.EVIDENCE_SCHEMA:
                self.assertTrue(d["fixture"] and d["evidence_id"].startswith("FIXTURE-") and ".fixture." in path.name)
                self.assertEqual(ev.validate_evidence(d, allow_fixtures=True), [], path.name)
                self.assertTrue(ev.validate_evidence(d), f"{path.name} must be refused without --allow-fixtures")
        empty = json.loads((INFRA / "examples" / "feed.empty.json").read_text())
        self.assertEqual(ev.validate_feed(empty), [])
        self.assertEqual(empty["feed_kind"], "empty")
        fixture = json.loads((INFRA / "examples" / "feed.fixture.json").read_text())
        self.assertEqual(fixture["feed_kind"], "fixture")
        self.assertEqual(ev.validate_feed(fixture, allow_fixtures=True), [])
        self.assertTrue(ev.validate_feed(fixture), "a fixture feed is refused by default")


if __name__ == "__main__":
    unittest.main()
