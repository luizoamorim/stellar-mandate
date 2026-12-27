"""JSON Schemas generated from the code constants (single source of truth).

`mt7 schema write` regenerates infra/testnet/schema/*.json; a test asserts the
committed files equal this output, and that only keywords supported by
jsonschema_lite are used. Cross-field rules that JSON Schema cannot express
(class rules, recomputed summaries) live in evidence.py and are documented in
docs/TASK-007-EVIDENCE.md.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict

from . import manifest as mf
from .evidence import (
    CLASSES,
    CONTRACT_ROLES,
    DEPLOYMENT_STATUSES,
    EVIDENCE_SCHEMA,
    FEED_KINDS,
    FEED_SCHEMA,
    LINK_KINDS,
    OPERATIONS,
    REJECTION_BASES,
    REJECTION_LAYERS,
    RESULTS,
    RPC_STATUSES,
    SCENARIO_STATUSES,
    STATE_SOURCES,
    SUBMISSION_STATUSES,
)
from .scenarios import OPS, REJECTION_CATEGORIES

DRAFT = "https://json-schema.org/draft/2020-12/schema"
HEX64 = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
HEX40 = {"type": "string", "pattern": "^[0-9a-f]{40}$"}
CONTRACT_ID = {"type": "string", "pattern": "^C[A-Z2-7]{55}$"}
ACCOUNT_ID = {"type": "string", "pattern": "^G[A-Z2-7]{55}$"}
AMOUNT = {"type": "string", "pattern": "^-?[0-9]{1,39}$"}
ID = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_.\\-]{2,95}$"}
RUN_ID = {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_.\\-]{0,63}$"}
TIME = {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$"}
UINT = {"type": "integer", "minimum": 0}
POS = {"type": "integer", "minimum": 1}


def nullable(schema: Dict) -> Dict:
    return {"anyOf": [schema, {"type": "null"}]}


def obj(props: Dict, required=(), additional=False) -> Dict:
    out = {"type": "object", "properties": props, "additionalProperties": additional}
    if required:
        out["required"] = list(required)
    return out


def state_snapshot() -> Dict:
    return obj({
        "holder_balance": AMOUNT,
        "allowance": AMOUNT,
        "recipients": {"type": "object", "additionalProperties": AMOUNT},
        "mandate": obj({"id": {"type": "string"}, "consumed": AMOUNT, "cap": AMOUNT, "sequence": UINT,
                        "revoked": {"type": "boolean"}, "last_corr": AMOUNT}, ["id"]),
    })


def evidence_schema() -> Dict:
    all_sources = sorted({s for v in STATE_SOURCES.values() for s in v})
    return {
        "$schema": DRAFT,
        "$id": "https://mandate.invalid/schema/" + EVIDENCE_SCHEMA,
        "title": "Mandate Testnet evidence record (v1, stabilised in R1)",
        "description": "Structural schema. Class rules (which facts each evidence_class may carry) are enforced by "
                       "scripts/testnet/mandate_testnet/evidence.py::validate_evidence and documented in docs/TASK-007-EVIDENCE.md.",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "evidence_id", "evidence_class", "fixture", "generated_at", "provenance",
                     "network", "operation", "outcome", "sanitization"],
        "properties": {
            "schema_version": {"const": EVIDENCE_SCHEMA},
            "evidence_id": ID,
            "evidence_class": {"enum": list(CLASSES)},
            "fixture": {"type": "boolean"},
            "generated_at": TIME,
            "provenance": obj({
                "producer": {"type": "string"}, "method": {"type": "string", "minLength": 1}, "git_commit": HEX40,
                "git_dirty": {"type": "boolean"}, "run_id": nullable(RUN_ID), "toolchain": {"type": "object"},
            }, ["method", "git_commit", "git_dirty"]),
            "network": obj({
                "name": {"enum": ["local", "testnet"]}, "passphrase_sha256": nullable(HEX64),
                "protocol_version": nullable(UINT), "rpc_host": nullable({"type": "string"}),
            }, ["name"]),
            "deployment": nullable(obj({"contracts": {"type": "object", "additionalProperties": obj(
                {"contract_id": CONTRACT_ID, "wasm_hash": nullable(HEX64)}, ["contract_id"])}})),
            "scenario": nullable(obj({"id": {"type": "string"}, "step": POS, "attempt": POS, "branch": nullable({"type": "string"})},
                                     ["id", "step"])),
            "operation": obj({
                "kind": {"enum": list(OPERATIONS)}, "actor": nullable({"type": "string"}),
                "contract_role": nullable({"enum": list(CONTRACT_ROLES)}), "function": nullable({"type": "string"}),
                "amount": AMOUNT, "recipient": nullable({"type": "string"}), "mandate_id": nullable({"type": "string"}),
                "sequence": nullable(UINT), "order": nullable({"type": "string"}), "eligible": {"type": "boolean"},
            }, ["kind"]),
            "transaction": nullable(obj({
                "hash": HEX64, "ledger": POS, "ledger_close_time": nullable(TIME), "result_code": nullable({"type": "string"}),
                "fee_charged_stroops": nullable(AMOUNT), "resources": {"type": "object"},
                "confirmation": obj({"method": {"type": "string"}, "status": {"enum": ["SUCCESS", "FAILED"]},
                                     "ledger": POS, "response_sha256": HEX64}, ["method", "status", "ledger", "response_sha256"]),
            }, ["hash", "ledger", "confirmation"])),
            "simulation": nullable(obj({
                "latest_ledger": nullable(POS), "min_resource_fee_stroops": nullable(AMOUNT), "cost": {"type": "object"},
                "error": nullable({"type": "string"}),
            })),
            "submission": nullable(obj({
                "status": {"enum": list(SUBMISSION_STATUSES)}, "rpc_status": {"enum": list(RPC_STATUSES)},
                "tx_hash": nullable(HEX64), "attempted_at": TIME, "latest_ledger_at_submission": nullable(POS),
                "error_result_xdr_sha256": nullable(HEX64),
            }, ["status", "rpc_status", "attempted_at"])),
            "offchain_order": nullable(obj({
                "signer": {"type": "string"}, "mandate_id": {"type": "string"}, "sequence": UINT,
                "signature_expiration_ledger": nullable(POS), "payload_sha256": nullable(HEX64),
            }, ["signer", "mandate_id", "sequence"])),
            "outcome": obj({
                "result": {"enum": list(RESULTS)}, "expected_result": nullable({"type": "string"}),
                "note": {"type": "string"},
                "rejection": nullable(obj({
                    "category": {"enum": list(REJECTION_CATEGORIES)}, "layer": {"enum": list(REJECTION_LAYERS)},
                    "basis": {"enum": list(REJECTION_BASES)},
                    "contract_error": nullable(obj({"contract_role": {"enum": list(CONTRACT_ROLES)}, "code": UINT},
                                                   ["contract_role", "code"])),
                    "message": nullable({"type": "string"}),
                }, ["category", "layer", "basis"])),
            }, ["result"]),
            "state": nullable(obj({"observed_via": {"enum": all_sources}, "before": nullable(state_snapshot()),
                                   "after": nullable(state_snapshot())}, ["observed_via"])),
            "links": {"type": "array", "items": obj({"kind": {"enum": list(LINK_KINDS)}, "url": {"type": "string"},
                                                     "subject": {"type": "string"}}, ["kind", "url", "subject"])},
            "sanitization": obj({"applied": {"type": "boolean"}, "version": UINT, "redactions": UINT}, ["applied", "version"]),
        },
    }


def feed_schema() -> Dict:
    entry = obj({
        "evidence_id": ID, "evidence_class": {"enum": list(CLASSES)}, "attempt": POS,
        "actor": nullable({"type": "string"}), "mandate_id": nullable({"type": "string"}), "sequence": nullable(UINT),
        "result": {"enum": list(RESULTS)}, "rejection_category": nullable({"enum": list(REJECTION_CATEGORIES)}),
        "rejection_layer": nullable({"enum": list(REJECTION_LAYERS)}),
        "matches_expectation": nullable({"type": "boolean"}), "state_matches_model": nullable({"type": "boolean"}),
        "tx_hash": nullable(HEX64), "ledger": nullable(POS),
        "submission_status": nullable({"enum": list(SUBMISSION_STATUSES)}), "submission_tx_hash": nullable(HEX64),
        "signature_expiration_ledger": nullable(POS), "explorer_url": nullable({"type": "string"}),
        "state_after": nullable(state_snapshot()), "fixture": {"type": "boolean"},
    }, ["evidence_id", "evidence_class", "attempt", "actor", "mandate_id", "sequence", "result", "rejection_category",
        "rejection_layer", "matches_expectation", "state_matches_model", "tx_hash", "ledger", "submission_status",
        "submission_tx_hash", "signature_expiration_ledger", "explorer_url", "state_after", "fixture"])
    observed = nullable(obj({
        "evidence_id": ID, "evidence_class": {"enum": list(CLASSES)}, "result": {"enum": list(RESULTS)},
        "rejection_category": nullable({"enum": list(REJECTION_CATEGORIES)}), "matches_expectation": nullable({"type": "boolean"}),
    }, ["evidence_id", "evidence_class", "result", "rejection_category", "matches_expectation"]))
    step = obj({
        "n": POS, "operation": {"enum": list(OPS)}, "executable": {"type": "boolean"},
        "actor": nullable({"type": "string"}), "amount": nullable(AMOUNT), "recipient": nullable({"type": "string"}),
        "mandate_id": nullable({"type": "string"}), "sequence": nullable(UINT), "order": nullable({"type": "string"}),
        "expected_result": {"enum": ["accepted", "rejected", "signed_offchain"]},
        "expected_reason": nullable({"enum": list(REJECTION_CATEGORIES)}),
        "after": {"type": "array", "items": POS},
        "ordering_verified": nullable({"type": "boolean"}), "order_binding_verified": nullable({"type": "boolean"}),
        "observed": observed, "evidence": {"type": "array", "items": entry},
    }, ["n", "operation", "executable", "actor", "amount", "recipient", "mandate_id", "sequence", "order",
        "expected_result", "expected_reason", "after", "ordering_verified", "order_binding_verified", "observed", "evidence"])
    vector_mandate = obj({"consumed": AMOUNT, "sequence": UINT, "revoked": {"type": "boolean"}}, ["consumed", "sequence", "revoked"])
    scenario = obj({
        "id": {"type": "string"}, "title": {"type": "string"}, "gated": {"type": "boolean"},
        "profile": {"enum": ["testnet", "local_only"]},
        "run_id": nullable(RUN_ID), "isolation": nullable({"enum": ["dedicated_run", "shared_run"]}),
        "status": {"enum": list(SCENARIO_STATUSES)},
        "coverage": obj({k: UINT for k in ("executable_steps", "executable_with_evidence", "offchain_steps",
                                           "offchain_with_evidence", "onchain_steps")},
                        ["executable_steps", "executable_with_evidence", "offchain_steps", "offchain_with_evidence", "onchain_steps"]),
        "expectation": obj({k: UINT for k in ("matched", "mismatched", "unevaluated")}, ["matched", "mismatched", "unevaluated"]),
        "expected_final": obj({"holder_balance": AMOUNT, "allowance": AMOUNT,
                               "recipients": {"type": "object", "additionalProperties": AMOUNT},
                               "mandates": {"type": "object", "additionalProperties": vector_mandate}},
                              ["holder_balance", "allowance", "recipients"]),
        "steps": {"type": "array", "items": step, "minItems": 1},
    }, ["id", "title", "gated", "run_id", "isolation", "status", "coverage", "expectation", "expected_final", "steps"])
    deployment = obj({
        "run_id": RUN_ID, "status": {"enum": list(DEPLOYMENT_STATUSES)}, "manifest_sha256": HEX64,
        "salt_namespace": nullable({"type": "string"}), "plan_sha256": nullable(HEX64),
        "contracts": {"type": "object", "additionalProperties": obj(
            {"contract_id": CONTRACT_ID, "wasm_hash": nullable(HEX64), "explorer_url": {"type": "string"}},
            ["contract_id", "wasm_hash", "explorer_url"])},
    }, ["run_id", "status", "manifest_sha256", "contracts"])
    return {
        "$schema": DRAFT,
        "$id": "https://mandate.invalid/schema/" + FEED_SCHEMA,
        "title": "Mandate Testnet public feed for the frontend (v1, stabilised in R1)",
        "description": "Every derived field (observed, statuses, coverage, expectation, summaries, ordering) is recomputed "
                       "by evidence.py::validate_feed and must agree. Consumers must never derive outcomes from expected_result.",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "generated_at", "producer", "feed_kind", "provenance_summary", "network",
                     "deployments", "actors", "parameters", "scenarios"],
        "properties": {
            "schema_version": {"const": FEED_SCHEMA},
            "generated_at": TIME,
            "producer": {"type": "string"},
            "feed_kind": {"enum": list(FEED_KINDS)},
            "projection": {"enum": ["technical", "public_confirmed"]},
            "provenance_summary": obj({
                "classes_present": {"type": "array", "items": {"enum": list(CLASSES)}, "uniqueItems": True},
                "evidence_count": UINT, "contains_network_evidence": {"type": "boolean"},
                "contains_onchain_transactions": {"type": "boolean"}, "contains_fixtures": {"type": "boolean"},
            }, ["classes_present", "evidence_count", "contains_network_evidence", "contains_onchain_transactions", "contains_fixtures"]),
            "network": obj({"name": {"const": "testnet"}, "passphrase_sha256": HEX64}, ["name", "passphrase_sha256"]),
            "deployments": {"type": "array", "items": deployment},
            "actors": {"type": "array", "items": obj({
                "role": {"type": "string"}, "display_name": {"type": "string"}, "address": nullable(ACCOUNT_ID),
                "funding": {"enum": ["required", "not_required"]}}, ["role", "display_name", "address", "funding"])},
            "parameters": {"type": "object", "additionalProperties": {"type": "string"}},
            "scenarios": {"type": "array", "items": scenario},
        },
    }


def manifest_schema() -> Dict:
    attempt = obj({
        "attempt": POS, "started_at": TIME, "finished_at": nullable(TIME),
        "status": {"enum": ["running", "succeeded", "failed", "unknown", "interrupted"]},
        "returncode": nullable({"type": "integer"}), "tx_hash": nullable(HEX64),
        "resolution": obj({"at": TIME, "attempt": POS, "outcome": {"enum": ["succeeded", "failed_onchain", "not_submitted"]},
                           "basis": nullable({"type": "string"}), "note": {"type": "string"},
                           "tx_hash": nullable(HEX64), "ledger": nullable(POS), "response_sha256": nullable(HEX64),
                           "checked_ledger": nullable(POS), "valid_until_ledger": nullable(POS),
                           "record_sha256": nullable(HEX64)}),
        "valid_from_ledger": nullable(POS), "valid_until_ledger": nullable(POS),
        "submission": {"enum": ["not_started", "started"]},
        # NOT_FOUND: the bounded polling observation of an attempt left `unknown`
        # (ledger null). It proves nothing; strict validation still requires
        # SUCCESS / FAILED for succeeded / failed_onchain steps.
        "confirmation": obj({"method": {"const": "rpc:getTransaction"},
                             "status": {"enum": ["SUCCESS", "FAILED", "NOT_FOUND"]},
                             "ledger": nullable(POS), "latest_ledger": POS, "response_sha256": nullable(HEX64),
                             "record_sha256": nullable(HEX64), "record": {"type": "object"}},
                            ["method", "status", "ledger"]),
    }, ["attempt", "started_at", "status"])
    step = obj({
        "id": {"type": "string"}, "kind": {"enum": ["builtin", "stellar"]}, "network": {"enum": ["none", "read", "write"]},
        "depends_on": {"type": "array", "items": {"type": "string"}}, "status": {"enum": list(mf.STATES)},
        "blocked_by": {"type": "array", "items": {"type": "string"}}, "attempts": UINT,
        "attempts_log": {"type": "array", "items": attempt},
        "started_at": nullable(TIME), "finished_at": nullable(TIME), "outputs": {"type": "object"},
        "error": nullable({"type": "object"}), "command": nullable({"type": "array", "items": {"type": "string"}}),
        "requires_explicit_retry": {"type": "boolean"},
    }, ["id", "kind", "network", "depends_on", "status", "blocked_by", "attempts", "attempts_log", "outputs"])
    return {
        "$schema": DRAFT,
        "$id": "https://mandate.invalid/schema/" + mf.SCHEMA,
        "title": "Mandate Testnet deployment manifest (run state)",
        "description": "Written atomically by the pipeline under the private state directory. Consistency rules: manifest.py::validate.",
        "type": "object",
        "additionalProperties": False,
        "required": ["schema_version", "run_id", "producer", "created_at", "updated_at", "plan", "network", "git",
                     "deployer", "toolchain", "salt_namespace", "parameters", "artifacts", "contracts", "steps", "history"],
        "properties": {
            "schema_version": {"const": mf.SCHEMA},
            "run_id": RUN_ID, "producer": {"type": "string"}, "created_at": TIME, "updated_at": TIME,
            "plan": obj({"path": {"type": "string"}, "sha256": HEX64, "phase": nullable({"type": "integer"})},
                        ["path", "sha256"]),
            "network": obj({"name": {"const": "testnet"}, "passphrase_sha256": HEX64, "rpc_host": {"type": "string"}},
                           ["name", "passphrase_sha256", "rpc_host"]),
            "git": obj({"commit": nullable(HEX40), "dirty": {"type": "boolean"}}, ["commit", "dirty"]),
            "deployer": obj({"address": nullable(ACCOUNT_ID), "confirmed_at": nullable(TIME)}, ["address", "confirmed_at"]),
            "toolchain": obj({"stellar_bin_sha256": nullable(HEX64)}),
            "salt_namespace": nullable({"type": "string", "pattern": "^v[0-9]+(-[a-z0-9]+)*$"}),
            "parameters": {"type": "object", "additionalProperties": {"type": "string", "pattern": "^[0-9]{1,10}$"}},
            "artifacts": nullable({"type": "object"}),
            "acknowledged_unknown": {"type": "array", "items": obj(
                {"run_id": RUN_ID, "steps": {"type": "array", "items": {"type": "string"}}, "at": TIME,
                 "binding": {"const": "attempt/v1"},
                 "attempts": {"type": "array", "items": obj(
                     {"step": {"type": "string"}, "attempt": nullable(POS), "started_at": nullable(TIME),
                      "tx_hash": nullable(HEX64), "condition": {"enum": ["unknown", "interrupted"]}},
                     ["step", "attempt", "started_at", "tx_hash", "condition"])},
                 "note": {"const": "abandoning a run does not undo its possible effects"}}, ["run_id", "steps", "at", "note"])},
            "abandoned": obj({"at": TIME, "note": {"type": "string"},
                              "effect": {"const": "abandoned: never writes again; possible effects of its writes are not undone"},
                              "uncertain_attempts": {"type": "array", "items": {"type": "string"}}},
                             ["at", "note", "effect", "uncertain_attempts"]),
            "contracts": {"type": "object", "additionalProperties": obj(
                {"contract_id": CONTRACT_ID, "wasm_hash": HEX64, "expected_contract_id": CONTRACT_ID,
                 "salt": HEX64, "salt_label": {"type": "string"}})},
            "steps": {"type": "array", "items": step},
            "history": {"type": "array", "items": {"type": "object"}},
        },
    }


SCHEMAS = {
    "evidence.v1.schema.json": evidence_schema,
    "feed.v1.schema.json": feed_schema,
    "manifest.v1.schema.json": manifest_schema,
}


def render(name: str) -> str:
    return json.dumps(SCHEMAS[name](), indent=2) + "\n"


def write_all(directory: Path) -> None:
    for name in SCHEMAS:
        (Path(directory) / name).write_text(render(name), encoding="utf-8")


def drift(directory: Path) -> Dict[str, bool]:
    out = {}
    for name in SCHEMAS:
        path = Path(directory) / name
        out[name] = not path.exists() or path.read_text(encoding="utf-8") != render(name)
    return out
