"""Evidence records (schema mandate.testnet.evidence/v1) and the public
frontend feed (schema mandate.testnet.feed/v1), stabilised in R1.

Evidence classes are mutually exclusive and never upgraded implicitly. Each
one states exactly which fact was observed:

  local_simulation        Rust host test, reference model or browser simulator
  network_simulation      simulateTransaction on Testnet; nothing signed/sent
  offchain_authorization  an order authorisation was prepared and signed off
                          the network (pre-signed order); nothing submitted
  submission_rejected     submission refused BEFORE inclusion (RPC ERROR /
                          TRY_AGAIN_LATER); not in any ledger, no fee
  pending_or_unknown      submitted and acknowledged without a terminal result
                          (`submitted_unconfirmed`), or possibly submitted
                          (`submission_uncertain`: timeout, no response)
  transaction_succeeded   terminal getTransaction status SUCCESS in a ledger
  transaction_failed      terminal getTransaction status FAILED in a ledger

Only the two transaction classes may carry an inclusion ledger, a terminal
confirmation or an explorer transaction link. A locally computed hash, a link,
a CLI error, a rejected simulation or a missing answer never proves inclusion.

The validator checks shape, internal consistency and correspondence with the
scenario specification; it cannot prove that a transaction exists. Proof is the
terminal getTransaction response (whose SHA-256 is recorded) and the explorer.
Test fixtures carry fixture=true, an id starting with FIXTURE- and are refused
unless explicitly allowed.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import PRODUCER, durable
from . import manifest as mf
from . import strkey
from .config import TESTNET_PASSPHRASE
from .errors import EvidenceError
from .jsonschema_lite import validate as schema_validate
from .manifest import now, sha256_text
from .sanitize import SANITIZER_VERSION, find_sensitive, sanitize_obj
from .scenarios import OFFCHAIN_OPS, REJECTION_CATEGORIES, run_scenario

EVIDENCE_SCHEMA = "mandate.testnet.evidence/v1"
FEED_SCHEMA = "mandate.testnet.feed/v1"
CLASSES = (
    "local_simulation",
    "network_simulation",
    "offchain_authorization",
    "submission_rejected",
    "pending_or_unknown",
    "transaction_succeeded",
    "transaction_failed",
)
NETWORK_CLASSES = CLASSES[1:]
TX_CLASSES = ("transaction_succeeded", "transaction_failed")
RESULTS = ("accepted", "rejected", "signed_offchain", "unknown")
RESULTS_BY_CLASS = {
    "local_simulation": ("accepted", "rejected", "signed_offchain"),
    "network_simulation": ("accepted", "rejected"),
    "offchain_authorization": ("signed_offchain",),
    "submission_rejected": ("rejected",),
    "pending_or_unknown": ("unknown",),
    "transaction_succeeded": ("accepted",),
    "transaction_failed": ("rejected",),
}
OPERATIONS = (
    "agent_transfer",
    "presign_order",
    "submit_presigned",
    "revoke_mandate",
    "grant_mandate",
    "set_allowance",
    "set_eligibility",
    "mint",
    "upload_wasm",
    "deploy_contract",
    "initialize",
    "configure",
    "read_state",
)
CONTRACT_ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token", "baseline_spender")
SUBMISSION_STATUSES = ("submitted_unconfirmed", "submission_uncertain", "rejected_before_inclusion")
SUBMISSION_BY_CLASS = {
    "pending_or_unknown": ("submitted_unconfirmed", "submission_uncertain"),
    "submission_rejected": ("rejected_before_inclusion",),
}
RPC_STATUSES = ("PENDING", "DUPLICATE", "TRY_AGAIN_LATER", "ERROR", "timeout", "no_response", "transport_error")
RPC_BY_SUBMISSION = {
    "submitted_unconfirmed": ("PENDING", "DUPLICATE"),
    "submission_uncertain": ("timeout", "no_response", "transport_error"),
    "rejected_before_inclusion": ("ERROR", "TRY_AGAIN_LATER"),
}
CONFIRMATION_STATUS = {"transaction_succeeded": "SUCCESS", "transaction_failed": "FAILED"}
CONFIRMATION_METHOD = "rpc:getTransaction"
REJECTION_LAYERS = ("contract", "authorization", "host", "transaction", "transport", "model")
REJECTION_BASES = ("contract_error_code", "host_diagnostic", "rpc_status", "reference_model", "none")
LAYERS_BY_CLASS = {
    "local_simulation": ("contract", "authorization", "host", "model"),
    "network_simulation": ("contract", "authorization", "host"),
    "submission_rejected": ("transaction", "transport"),
    "transaction_failed": ("contract", "authorization", "host"),
}
UNSPECIFIC_CATEGORIES = ("other", "inconclusive")
STATE_SOURCES = {
    "local_simulation": ("host_test", "reference_model", "browser_simulator"),
    "network_simulation": ("simulation_result", "contract_read"),
    "offchain_authorization": ("contract_read",),
    "submission_rejected": ("contract_read",),
    "pending_or_unknown": ("contract_read",),
    "transaction_succeeded": ("contract_read", "transaction_meta"),
    "transaction_failed": ("contract_read", "transaction_meta"),
}
NO_AFTER_STATE = ("offchain_authorization", "pending_or_unknown")
LINK_KINDS = ("explorer_tx", "explorer_contract", "explorer_account")
LINK_SEGMENT = {"explorer_tx": "tx", "explorer_contract": "contract", "explorer_account": "account"}
ALLOWED_LINK_HOSTS = ("stellar.expert",)
CANONICAL_LINK_RE = re.compile(r"^https://stellar\.expert/explorer/testnet/(tx|contract|account)/([A-Za-z0-9]+)$")
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{2,95}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,63}$")
AMOUNT_RE = re.compile(r"^-?[0-9]{1,39}$")
FIXTURE_PREFIX = "FIXTURE-"
TESTNET_PASSPHRASE_SHA256 = sha256_text(TESTNET_PASSPHRASE)
# Strength of what a class proves, used to pick the observed fact of a step.
STRENGTH = {
    "local_simulation": 1,
    "network_simulation": 2,
    "offchain_authorization": 3,
    "pending_or_unknown": 4,
    "submission_rejected": 5,
    "transaction_succeeded": 6,
    "transaction_failed": 6,
}
SCENARIO_STATUSES = ("no_evidence", "incomplete", "pending", "local_only", "network_simulated", "on_chain", "mixed")
DEPLOYMENT_STATUSES = ("not_deployed", "partial", "deployed_unverified", "verified", "bootstrapped")
FEED_KINDS = ("empty", "fixture", "real")


def _amt(value) -> Optional[int]:
    if isinstance(value, str) and AMOUNT_RE.match(value):
        return int(value)
    return None


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _state_problems(state: dict, path: str) -> List[str]:
    problems = []
    if not isinstance(state, dict):
        return [f"{path} must be an object"]
    for key in ("holder_balance", "allowance"):
        if key in state and _amt(state[key]) is None:
            problems.append(f"{path}.{key} must be a decimal string (i128-safe)")
    for name, value in (state.get("recipients") or {}).items():
        if _amt(value) is None:
            problems.append(f"{path}.recipients.{name} must be a decimal string")
    mandate = state.get("mandate")
    if mandate is not None:
        if not isinstance(mandate, dict) or not mandate.get("id"):
            problems.append(f"{path}.mandate.id required")
        else:
            for key in ("consumed", "cap"):
                if key in mandate and _amt(mandate[key]) is None:
                    problems.append(f"{path}.mandate.{key} must be a decimal string")
            if "sequence" in mandate and not (_is_int(mandate["sequence"]) and mandate["sequence"] >= 0):
                problems.append(f"{path}.mandate.sequence must be a non-negative integer")
            if "revoked" in mandate and not isinstance(mandate["revoked"], bool):
                problems.append(f"{path}.mandate.revoked must be boolean")
    return problems


def _link_problems(links: List[dict], contracts: Dict[str, dict], tx_hash: Optional[str], cls: str) -> List[str]:
    p = []
    contract_ids = {c.get("contract_id") for c in contracts.values() if isinstance(c, dict)}
    for i, link in enumerate(links):
        kind = link.get("kind")
        if kind not in LINK_KINDS:
            p.append(f"links[{i}].kind invalid")
            continue
        m = CANONICAL_LINK_RE.match(str(link.get("url", "")))
        if not m or m.group(1) != LINK_SEGMENT[kind]:
            p.append(f"links[{i}] must be the canonical https Testnet explorer URL for its kind on an allow-listed host")
            continue
        if link.get("subject") != m.group(2):
            p.append(f"links[{i}].subject must be exactly the id in the URL")
        if kind == "explorer_tx":
            if cls not in TX_CLASSES:
                p.append(f"{cls} must not link to a transaction (inclusion not confirmed)")
            elif m.group(2) != tx_hash:
                p.append(f"links[{i}] transaction link must point at transaction.hash")
        if kind == "explorer_contract" and m.group(2) not in contract_ids:
            p.append(f"links[{i}] contract link must reference a contract of deployment.contracts")
    return p


def validate_evidence(doc: dict, *, allow_fixtures: bool = False, error_map: Optional[dict] = None) -> List[str]:
    """Shape and class rules. `error_map` ({role: {code: category}}) is the
    typed-error mapping from Claude A (A-08); when given, contract error codes
    must map to the declared category."""
    p: List[str] = []
    if not isinstance(doc, dict):
        return ["evidence must be a JSON object"]
    if doc.get("schema_version") != EVIDENCE_SCHEMA:
        return [f"schema_version must be {EVIDENCE_SCHEMA}"]
    for key in ("evidence_id", "evidence_class", "fixture", "generated_at", "provenance", "network", "operation", "outcome", "sanitization"):
        if key not in doc:
            p.append(f"missing {key}")
    if p:
        return p
    from .schemas import evidence_schema

    structural = schema_validate(doc, evidence_schema())
    if structural:
        return ["schema: " + e for e in structural]
    for key in ("provenance", "network", "operation", "outcome", "sanitization"):
        if not isinstance(doc[key], dict):
            p.append(f"{key} must be an object")
    for key in ("transaction", "simulation", "submission", "offchain_order", "state", "deployment", "scenario"):
        if doc.get(key) is not None and not isinstance(doc[key], dict):
            p.append(f"{key} must be an object or null")
    if not isinstance(doc.get("links", []), list) or not all(isinstance(l, dict) for l in doc.get("links") or []):
        p.append("links must be a list of objects")
    if p:
        return p
    cls = doc["evidence_class"]
    if cls not in CLASSES:
        return [f"evidence_class must be one of {CLASSES}"]
    if not ID_RE.match(str(doc["evidence_id"])):
        p.append("evidence_id has invalid format")

    prov = doc["provenance"]
    fixture = doc.get("fixture")
    if not isinstance(fixture, bool):
        p.append("fixture must be an explicit boolean")
    else:
        if fixture and not allow_fixtures:
            p.append("fixture evidence refused (test data must never be presented as real)")
        if fixture != str(doc["evidence_id"]).startswith(FIXTURE_PREFIX):
            p.append(f"evidence_id must start with {FIXTURE_PREFIX} exactly when fixture=true")
        if fixture and prov.get("run_id") is not None and not str(prov.get("run_id")).startswith("fixture"):
            p.append("fixture evidence must use a run_id starting with 'fixture'")
        if not fixture and str(prov.get("git_commit", "")) == "0" * 40:
            p.append("real evidence cannot use the all-zero commit")
    if not strkey.HEX40_RE.match(str(prov.get("git_commit", ""))):
        p.append("provenance.git_commit must be a 40-hex commit id")
    if not isinstance(prov.get("git_dirty"), bool):
        p.append("provenance.git_dirty must be boolean")
    elif fixture is False and cls in NETWORK_CLASSES and prov["git_dirty"]:
        p.append("real network evidence requires a clean git tree (D-09)")
    if not prov.get("method"):
        p.append("provenance.method required")
    if cls in NETWORK_CLASSES and not RUN_ID_RE.match(str(prov.get("run_id") or "")):
        p.append("network evidence requires provenance.run_id")

    net = doc["network"]
    tx = doc.get("transaction")
    sim = doc.get("simulation") or {}
    sub = doc.get("submission")
    order = doc.get("offchain_order")
    links = doc.get("links") or []
    outcome = doc["outcome"]
    result = outcome.get("result")
    rejection = outcome.get("rejection")
    op = doc["operation"]
    contracts = (doc.get("deployment") or {}).get("contracts") or {}

    # network identity ----------------------------------------------------------
    if cls == "local_simulation":
        if net.get("name") != "local":
            p.append("local_simulation must use network.name 'local'")
        if links:
            p.append("local_simulation must not carry explorer links")
    else:
        if net.get("name") != "testnet" or net.get("passphrase_sha256") != TESTNET_PASSPHRASE_SHA256:
            p.append("network evidence must identify Testnet (name + passphrase_sha256)")
        if not _is_int(net.get("protocol_version")):
            p.append("network evidence must record network.protocol_version (from RPC)")
        if not net.get("rpc_host"):
            p.append("network evidence must record network.rpc_host")

    # inclusion facts belong to the transaction classes only ---------------------
    if cls in TX_CLASSES:
        tx = tx or {}
        if not strkey.HEX64_RE.match(str(tx.get("hash") or "")):
            p.append(f"{cls} requires transaction.hash (64 lowercase hex)")
        if not (_is_int(tx.get("ledger")) and tx["ledger"] > 0):
            p.append(f"{cls} requires transaction.ledger (inclusion ledger)")
        conf = tx.get("confirmation") if isinstance(tx.get("confirmation"), dict) else {}
        if conf.get("method") != CONFIRMATION_METHOD:
            p.append(f"{cls} requires transaction.confirmation.method '{CONFIRMATION_METHOD}' (terminal response)")
        if conf.get("status") != CONFIRMATION_STATUS[cls]:
            p.append(f"{cls} requires terminal confirmation status {CONFIRMATION_STATUS[cls]}")
        if conf.get("ledger") != tx.get("ledger"):
            p.append("transaction.confirmation.ledger must equal transaction.ledger")
        if not strkey.HEX64_RE.match(str(conf.get("response_sha256") or "")):
            p.append("transaction.confirmation.response_sha256 (sanitized terminal response) required")
        tx_hash = tx.get("hash") if isinstance(tx.get("hash"), str) else None
        if not tx_hash or not any(l.get("kind") == "explorer_tx" and l.get("subject") == tx_hash for l in links):
            p.append(f"{cls} requires an explorer_tx link to transaction.hash")
        if sub is not None and sub.get("status") != "submitted_unconfirmed":
            p.append("a confirmed transaction may only keep a submitted_unconfirmed submission record")
    else:
        tx_hash = None
        if tx is not None:
            p.append(f"{cls} must not carry a transaction object (no inclusion confirmed)")

    if cls == "network_simulation" and not _is_int(sim.get("latest_ledger")):
        p.append("network_simulation requires simulation.latest_ledger")

    if cls in SUBMISSION_BY_CLASS:
        if not isinstance(sub, dict):
            p.append(f"{cls} requires a submission record")
        else:
            status = sub.get("status")
            if status not in SUBMISSION_BY_CLASS[cls]:
                p.append(f"{cls} requires submission.status in {SUBMISSION_BY_CLASS[cls]}")
            elif sub.get("rpc_status") not in RPC_BY_SUBMISSION[status]:
                p.append(f"submission.rpc_status for {status} must be one of {RPC_BY_SUBMISSION[status]}")
            if status == "submitted_unconfirmed" and not strkey.HEX64_RE.match(str(sub.get("tx_hash") or "")):
                p.append("submitted_unconfirmed requires submission.tx_hash returned by sendTransaction")
            if sub.get("tx_hash") is not None and not strkey.HEX64_RE.match(str(sub.get("tx_hash"))):
                p.append("submission.tx_hash must be 64 lowercase hex")
            if not sub.get("attempted_at"):
                p.append("submission.attempted_at required")
    elif sub is not None and cls not in TX_CLASSES:
        p.append(f"{cls} must not carry a submission record (nothing was submitted)")

    if cls == "offchain_authorization" or (cls == "local_simulation" and result == "signed_offchain"):
        if not isinstance(order, dict):
            p.append("an off-chain order requires offchain_order")
        else:
            if not order.get("signer"):
                p.append("offchain_order.signer required")
            if not order.get("mandate_id"):
                p.append("offchain_order.mandate_id required")
            if not (_is_int(order.get("sequence")) and order["sequence"] >= 0):
                p.append("offchain_order.sequence must be a non-negative integer")
            if cls == "offchain_authorization":
                if not (_is_int(order.get("signature_expiration_ledger")) and order["signature_expiration_ledger"] > 0):
                    p.append("offchain_order.signature_expiration_ledger required")
                if not strkey.HEX64_RE.match(str(order.get("payload_sha256") or "")):
                    p.append("offchain_order.payload_sha256 (hash of the signed authorisation preimage) required")
    elif order is not None and op.get("kind") != "submit_presigned":
        p.append("offchain_order only belongs to an off-chain preparation")

    # result and rejection -------------------------------------------------------
    if result not in RESULTS:
        p.append(f"outcome.result must be one of {RESULTS}")
    elif result not in RESULTS_BY_CLASS[cls]:
        p.append(f"{cls} requires outcome.result in {RESULTS_BY_CLASS[cls]}")
    if (op.get("kind") in OFFCHAIN_OPS) != (result == "signed_offchain"):
        p.append("signed_offchain is the result of presign_order only (and presign_order never executes)")
    if result == "rejected":
        p += _rejection_problems(rejection, cls, error_map)
    elif rejection:
        p.append("only rejected outcomes may carry a rejection")

    # operation -------------------------------------------------------------------
    if op.get("kind") not in OPERATIONS:
        p.append(f"operation.kind must be one of {OPERATIONS}")
    if "amount" in op and _amt(op["amount"]) is None:
        p.append("operation.amount must be a decimal string")
    if op.get("sequence") is not None and not (_is_int(op["sequence"]) and op["sequence"] >= 0):
        p.append("operation.sequence must be a non-negative integer")
    role = op.get("contract_role")
    if role is not None and role not in CONTRACT_ROLES:
        p.append(f"operation.contract_role must be one of {CONTRACT_ROLES}")
    for r, c in contracts.items():
        if not isinstance(c, dict):
            p.append(f"deployment.contracts.{r} must be an object")
            continue
        if r not in CONTRACT_ROLES:
            p.append(f"deployment.contracts.{r}: unknown role")
        if not strkey.is_valid("contract", c.get("contract_id")):
            p.append(f"deployment.contracts.{r}.contract_id invalid")
        if c.get("wasm_hash") is not None and not strkey.HEX64_RE.match(str(c["wasm_hash"])):
            p.append(f"deployment.contracts.{r}.wasm_hash invalid")
    if cls in NETWORK_CLASSES and op.get("kind") != "upload_wasm":
        if not contracts:
            p.append("network evidence must reference deployed contracts")
        elif role is not None and role not in contracts:
            p.append("operation.contract_role must be one of the referenced deployment.contracts")

    # state ---------------------------------------------------------------------------
    state = doc.get("state")
    if state:
        source = state.get("observed_via")
        if source not in STATE_SOURCES[cls]:
            p.append(f"state.observed_via for {cls} must be one of {STATE_SOURCES[cls]}")
        before, after = state.get("before") or {}, state.get("after") or {}
        p += _state_problems(before, "state.before") + _state_problems(after, "state.after")
        if cls in NO_AFTER_STATE and after:
            p.append(f"{cls} cannot report a state after the operation (no terminal result)")
        if result == "rejected" and before and after and before != after:
            p.append("rejected operation must leave observed state unchanged")
        if result == "accepted" and op.get("kind") in ("agent_transfer", "submit_presigned") and before and after:
            p += _transfer_arithmetic(op, before, after)

    p += _link_problems(links, contracts, tx_hash, cls)

    san = doc["sanitization"]
    if san.get("applied") is not True or san.get("version") != SANITIZER_VERSION:
        p.append("sanitization.applied must be true for the current sanitizer version")
    leaks = find_sensitive(doc)
    if leaks:
        p.append("sensitive data present at: " + ", ".join(leaks))
    return p


def _rejection_problems(rejection, cls: str, error_map: Optional[dict]) -> List[str]:
    p = []
    if not isinstance(rejection, dict) or rejection.get("category") not in REJECTION_CATEGORIES:
        return ["rejected outcome requires rejection.category from the closed list"]
    category = rejection["category"]
    layer, basis = rejection.get("layer"), rejection.get("basis")
    if layer not in LAYERS_BY_CLASS.get(cls, ()):
        p.append(f"rejection.layer for {cls} must be one of {LAYERS_BY_CLASS.get(cls, ())}")
    if basis not in REJECTION_BASES:
        p.append(f"rejection.basis must be one of {REJECTION_BASES}")
        return p
    if basis == "reference_model" and cls != "local_simulation":
        p.append("a reference-model basis is only valid for local_simulation")
    if basis == "contract_error_code":
        err = rejection.get("contract_error") if isinstance(rejection.get("contract_error"), dict) else {}
        if err.get("contract_role") not in CONTRACT_ROLES or not (_is_int(err.get("code")) and err["code"] >= 0):
            p.append("contract_error_code basis requires contract_error {contract_role, code}")
        elif layer != "contract":
            p.append("a contract error code belongs to layer 'contract'")
        elif error_map is not None:
            mapped = (error_map.get(err["contract_role"]) or {}).get(str(err["code"]))
            if mapped is None:
                p.append("contract error code is not in the typed-error map (A-08)")
            elif mapped != category:
                p.append(f"contract error code maps to {mapped}, not {category}")
    if category not in UNSPECIFIC_CATEGORIES and basis in ("rpc_status", "none"):
        p.append(f"category {category} needs evidence of its cause (contract error code, host diagnostic or model); "
                 "use 'inconclusive' otherwise")
    if basis == "host_diagnostic" and layer not in ("authorization", "host"):
        p.append("a host diagnostic basis belongs to layer 'authorization' or 'host'")
    return p


def _transfer_arithmetic(op: dict, before: dict, after: dict) -> List[str]:
    p = []
    amount = _amt(op.get("amount"))
    if amount is None:
        return p
    for key in ("holder_balance", "allowance"):
        b, a = _amt(before.get(key)), _amt(after.get(key))
        if b is not None and a is not None and b - a != amount:
            p.append(f"accepted transfer: {key} delta must equal amount")
    recipient = op.get("recipient")
    rb = _amt((before.get("recipients") or {}).get(recipient, "0")) if before.get("recipients") is not None else None
    ra = _amt((after.get("recipients") or {}).get(recipient)) if after.get("recipients") is not None else None
    if rb is not None and ra is not None and ra - rb != amount:
        p.append("accepted transfer: recipient balance delta must equal amount")
    mb, ma = before.get("mandate"), after.get("mandate")
    if isinstance(mb, dict) and isinstance(ma, dict):
        if mb.get("id") != ma.get("id"):
            p.append("state.before and state.after must describe the same mandate")
        if _amt(ma.get("consumed")) is not None and _amt(mb.get("consumed")) is not None and \
                _amt(ma["consumed"]) - _amt(mb["consumed"]) != amount:
            p.append("accepted transfer: mandate consumption delta must equal amount")
        if _is_int(ma.get("sequence")) and _is_int(mb.get("sequence")) and ma["sequence"] != mb["sequence"] + 1:
            p.append("accepted transfer: mandate sequence must advance by one")
        if op.get("mandate_id") and mb.get("id") and mb["id"] != op["mandate_id"]:
            p.append("state mandate must be the operation's mandate")
    return p


def require_valid(doc: dict, **kwargs) -> None:
    problems = validate_evidence(doc, **kwargs)
    if problems:
        raise EvidenceError(f"evidence {doc.get('evidence_id', '?')} invalid:\n  - " + "\n  - ".join(problems))


# correspondence with the scenario specification ------------------------------

def model_steps(spec: dict) -> Dict[Tuple[str, int], dict]:
    """(scenario, step) -> step spec + model expectation (operation, before, after)."""
    out = {}
    for scenario in spec["scenarios"]:
        run = run_scenario(spec, copy.deepcopy(scenario))
        for step, trace in zip(scenario["steps"], run["trace"]):
            out[(scenario["id"], step["n"])] = {"scenario": scenario, "step": step, "trace": trace}
    return out


def correspondence_problems(doc: dict, models: Dict[Tuple[str, int], dict]) -> List[str]:
    """Evidence must describe exactly the step it claims to prove."""
    sc = doc.get("scenario")
    if not sc:
        return []
    key = (sc.get("id"), sc.get("step"))
    if key not in models:
        return [f"scenario {sc.get('id')} step {sc.get('step')} does not exist"]
    if sc.get("attempt") is not None and not (_is_int(sc["attempt"]) and sc["attempt"] >= 1):
        return ["scenario.attempt must be a positive integer"]
    expected = models[key]["trace"]["operation"]
    op = doc.get("operation") or {}
    p = []
    if op.get("kind") != expected["kind"]:
        return [f"operation {op.get('kind')} does not match step operation {expected['kind']}"]
    for field in ("actor", "amount", "recipient", "mandate_id", "sequence", "contract_role"):
        want = expected.get(field)
        if want is None:
            continue
        have = op.get(field)
        if field in ("actor", "amount", "recipient", "mandate_id") and have is None:
            p.append(f"operation.{field} required for this step (expected {want})")
        elif have is not None and have != want:
            p.append(f"operation.{field} {have!r} does not match the step ({want!r})")
    order = doc.get("offchain_order")
    if isinstance(order, dict) and doc.get("outcome", {}).get("result") == "signed_offchain":
        if order.get("signer") != expected.get("actor") or order.get("mandate_id") != expected.get("mandate_id") \
                or order.get("sequence") != expected.get("sequence"):
            p.append("offchain_order (signer, mandate, sequence) does not match the step")
    return p


def state_matches_model(doc: dict, trace: dict) -> Optional[bool]:
    after = ((doc.get("state") or {}).get("after")) or None
    if not after:
        return None
    model = trace["after"]
    checks = []
    for key in ("holder_balance", "allowance"):
        if key in after:
            checks.append(after[key] == str(model[key]))
    for name, value in (after.get("recipients") or {}).items():
        checks.append(value == str(model["recipients"].get(name, 0)))
    mandate = after.get("mandate")
    if isinstance(mandate, dict) and mandate.get("id") in (model.get("mandates") or {}):
        m = model["mandates"][mandate["id"]]
        if "consumed" in mandate:
            checks.append(mandate["consumed"] == str(m["consumed"]))
        if "sequence" in mandate:
            checks.append(mandate["sequence"] == m["sequence"])
        if "revoked" in mandate:
            checks.append(mandate["revoked"] == m["revoked"])
    return all(checks) if checks else None


def sanitize_evidence(doc: dict) -> dict:
    clean, count = sanitize_obj(doc)
    prior = (doc.get("sanitization") or {}).get("redactions", 0) if isinstance(doc.get("sanitization"), dict) else 0
    clean["sanitization"] = {"applied": True, "version": SANITIZER_VERSION, "redactions": prior + count}
    return clean


def explorer_links(explorer: Dict[str, str], tx_hash: Optional[str] = None, contracts: Optional[Dict[str, str]] = None) -> List[dict]:
    links = []
    if tx_hash:
        links.append({"kind": "explorer_tx", "url": explorer["tx"].replace("{hash}", tx_hash), "subject": tx_hash})
    for _, cid in sorted((contracts or {}).items()):
        links.append({"kind": "explorer_contract", "url": explorer["contract"].replace("{id}", cid), "subject": cid})
    return links


def load_evidence_dir(directory: Optional[Path], allow_fixtures: bool) -> List[dict]:
    docs = []
    if directory is None or not Path(directory).exists():
        return docs
    for path in sorted(Path(directory).glob("*.json")):
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise EvidenceError(f"{path.name}: invalid JSON ({exc})")
        require_valid(doc, allow_fixtures=allow_fixtures)
        docs.append(doc)
    ids = [d["evidence_id"] for d in docs]
    if len(ids) != len(set(ids)):
        raise EvidenceError("duplicate evidence_id values in evidence directory")
    return docs


# feed -------------------------------------------------------------------------

def _canonical(explorer: Dict[str, str], kind: str, subject: str) -> str:
    return explorer["tx"].replace("{hash}", subject) if kind == "tx" else explorer[kind].replace("{id}", subject)


def _matches(entry: dict, step: dict) -> Optional[bool]:
    """None when the outcome is unknown: a pending result is not a mismatch."""
    if entry["result"] == "unknown":
        return None
    if entry["result"] != step["expected_result"]:
        return False
    if entry["result"] == "rejected":
        return entry.get("rejection_category") == step.get("expected_reason")
    return True


def _observed(entries: List[dict]) -> Optional[dict]:
    if not entries:
        return None
    top = max(entries, key=lambda e: (e["attempt"], STRENGTH[e["evidence_class"]], e["evidence_id"]))
    return {k: top[k] for k in ("evidence_id", "evidence_class", "result", "rejection_category", "matches_expectation")}


def _entry_by_id(step: dict, evidence_id: str) -> Optional[dict]:
    """None when `observed` names an entry that does not exist (refused by
    validate_feed); dependent computations then stay undetermined (null)."""
    return next((e for e in step["evidence"] if e["evidence_id"] == evidence_id), None)


def _ordering(step: dict, by_n: Dict[int, dict]) -> Optional[bool]:
    refs = step.get("after") or []
    if not refs or not step.get("observed"):
        return None
    mine = _entry_by_id(step, step["observed"]["evidence_id"])
    if mine is None or mine["evidence_class"] not in TX_CLASSES:
        return None
    verdicts = []
    for ref in refs:
        other = by_n.get(ref)
        if other is None or not other.get("observed"):
            return None
        theirs = _entry_by_id(other, other["observed"]["evidence_id"])
        if theirs is None:
            return None
        if theirs["evidence_class"] in TX_CLASSES:
            verdicts.append(theirs["ledger"] < mine["ledger"])
        elif theirs["evidence_class"] == "offchain_authorization":
            exp = theirs.get("signature_expiration_ledger")
            verdicts.append(None if exp is None else exp > mine["ledger"])
        else:
            return None
    if False in verdicts:
        return False
    return None if None in verdicts else True


def _order_binding(step: dict, steps: List[dict]) -> Optional[bool]:
    if step["operation"] != "submit_presigned" or not step.get("observed"):
        return None
    presign = next((s for s in steps if s["operation"] == "presign_order" and s.get("order") == step.get("order")), None)
    if presign is None or not presign.get("observed"):
        return None
    mine = _entry_by_id(step, step["observed"]["evidence_id"])
    theirs = _entry_by_id(presign, presign["observed"]["evidence_id"])
    if mine is None or theirs is None or None in (mine.get("sequence"), theirs.get("sequence")):
        return None
    return (mine.get("actor"), mine.get("mandate_id"), mine.get("sequence")) == \
        (theirs.get("actor"), theirs.get("mandate_id"), theirs.get("sequence"))


def _summarise(steps: List[dict], public: bool = False) -> dict:
    executable = [s for s in steps if s["executable"]]
    offchain = [s for s in steps if not s["executable"]]
    observed_exec = [s["observed"] for s in executable if s["observed"]]
    coverage = {
        "executable_steps": len(executable),
        "executable_with_evidence": len(observed_exec),
        "offchain_steps": len(offchain),
        "offchain_with_evidence": sum(1 for s in offchain if s["observed"]),
        "onchain_steps": sum(1 for o in observed_exec if o["evidence_class"] in TX_CLASSES),
    }
    expectation = {
        "matched": sum(1 for s in steps if s["observed"] and s["observed"]["matches_expectation"] is True),
        "mismatched": sum(1 for s in steps if s["observed"] and s["observed"]["matches_expectation"] is False),
        "unevaluated": sum(1 for s in steps if not s["observed"] or s["observed"]["matches_expectation"] is None),
    }
    counted = executable if public else steps  # the public projection never carries off-chain preparation
    if not any(s["evidence"] for s in steps):
        status = "no_evidence"
    elif any(not s["observed"] for s in counted):
        status = "incomplete"
    else:
        kinds = {o["evidence_class"] for o in observed_exec}
        # Only the observations that exist: the public projection removes the
        # off-chain preparation on purpose (Codex C, TASK-009 R3 / TASK-010).
        off_kinds = {s["observed"]["evidence_class"] for s in offchain if s["observed"]}
        if "pending_or_unknown" in kinds:
            status = "pending"
        elif kinds <= {"local_simulation"} and off_kinds <= {"local_simulation"}:
            status = "local_only"
        elif kinds <= {"network_simulation"} and off_kinds <= {"offchain_authorization", "local_simulation"}:
            status = "network_simulated"
        elif kinds <= set(TX_CLASSES) and (public or off_kinds <= {"offchain_authorization"}):
            status = "on_chain"
        else:
            status = "mixed"
    return {"status": status, "coverage": coverage, "expectation": expectation}


def deployment_status(manifest: Optional[dict], plan: Optional[dict]) -> str:
    """Deployment stage of a manifest. Never summarises unproven steps: the
    manifest must pass the strict profile first (Codex B R1 final §4: the
    summary alone reported `verified` for 8 writes without proof)."""
    if not manifest or not plan:
        return "not_deployed"
    problems = mf.validate(manifest, plan=plan, run_id=manifest.get("run_id"), strict=True)
    if problems:
        raise EvidenceError("deployment status refused: manifest proofs invalid:\n  - " + "\n  - ".join(problems))
    return _stage_status(manifest, plan)


def _stage_status(manifest: dict, plan: dict) -> str:
    """Pure stage summary; only for manifests already strictly validated."""
    status = {s["id"]: s["status"] for s in manifest.get("steps", [])}

    def done(stages):
        ids = [s["id"] for s in plan["steps"] if s.get("stage") in stages]
        return ids, [i for i in ids if status.get(i) == "succeeded"]

    deploy_ids, deploy_ok = done(("upload", "deploy"))
    if not deploy_ok:
        return "not_deployed"
    if len(deploy_ok) < len(deploy_ids):
        return "partial"
    verify_ids, verify_ok = done(("verify_deployment",))
    if len(verify_ok) < len(verify_ids):
        return "deployed_unverified"
    boot_ids, boot_ok = done(("bootstrap", "check"))
    return "bootstrapped" if len(boot_ok) == len(boot_ids) else "verified"


STATIC_STEP_FIELDS = ("n", "operation", "executable", "actor", "amount", "recipient", "mandate_id", "sequence",
                      "order", "expected_result", "expected_reason", "after")
PROFILES = ("testnet", "local_only")


def static_step(step: dict, model: dict) -> dict:
    """Facts of a step that come from the scenario specification and the
    reference model only (never from evidence)."""
    exp_op = model["trace"]["operation"]
    return {
        "n": step["n"],
        "operation": step["op"],
        "executable": step["op"] not in OFFCHAIN_OPS,
        "actor": exp_op.get("actor"),
        "amount": exp_op.get("amount") if exp_op.get("amount") not in (None, "None") else None,
        "recipient": exp_op.get("recipient"),
        "mandate_id": exp_op.get("mandate_id"),
        "sequence": exp_op.get("sequence"),
        "order": step.get("order"),
        "expected_result": step["expect"],
        "expected_reason": step.get("reason"),
        "after": list(step.get("after", [])),
    }


def spec_problems(feed: dict, spec: dict) -> List[str]:
    """Every fact that the feed repeats from scenarios.v1.json must be exactly
    the specification's (a feed with amount 51 for C.1 is refused)."""
    p = []
    if feed.get("parameters") != spec["parameters"]:
        p.append("parameters differ from the scenario specification")
    models = model_steps(spec)
    want_ids = [sc["id"] for sc in spec["scenarios"]]
    have = {s["id"]: s for s in feed.get("scenarios", [])}
    if [s["id"] for s in feed.get("scenarios", [])] != want_ids:
        p.append(f"scenarios must be exactly {want_ids} in order")
    for sc in spec["scenarios"]:
        fs = have.get(sc["id"])
        if fs is None:
            continue
        for key, want in (("title", sc["title"]), ("gated", sc.get("gated", True)),
                          ("profile", sc.get("profile", "testnet")), ("expected_final", sc.get("expected_final", {}))):
            got = fs.get(key, "testnet" if key == "profile" else None)
            if got != want:
                p.append(f"scenario {sc['id']}: {key} differs from the specification")
        if len(fs.get("steps", [])) != len(sc["steps"]):
            p.append(f"scenario {sc['id']}: step count differs from the specification")
            continue
        for step, fstep in zip(sc["steps"], fs["steps"]):
            want = static_step(step, models[(sc["id"], step["n"])])
            for key in STATIC_STEP_FIELDS:
                if fstep.get(key) != want[key]:
                    p.append(f"scenario {sc['id']} step {step['n']}: {key} {fstep.get(key)!r} differs from the specification ({want[key]!r})")
    return p


def verify_confirmations(evidence: List[dict], responses_dir: Optional[Path]) -> List[str]:
    """Each confirmed transaction must be backed by its stored, sanitized
    getTransaction response (digest, status, ledger and hash re-checked)."""
    from . import collector

    p = []
    for d in evidence:
        if d.get("evidence_class") not in TX_CLASSES:
            continue
        tx = d.get("transaction") or {}
        conf = tx.get("confirmation") or {}
        digest = conf.get("response_sha256")
        path = Path(responses_dir) / f"{digest}.json" if responses_dir and digest else None
        if path is None or not path.is_file():
            p.append(f"{d.get('evidence_id')}: terminal response {str(digest)[:12]} not available for verification")
            continue
        try:
            term = collector.terminal_from_response(json.loads(path.read_text(encoding="utf-8")), tx.get("hash"))
        except (EvidenceError, json.JSONDecodeError) as exc:
            p.append(f"{d.get('evidence_id')}: terminal response invalid ({exc})")
            continue
        if term["response_sha256"] != digest:
            p.append(f"{d.get('evidence_id')}: terminal response digest mismatch")
        if term["status"] != CONFIRMATION_STATUS[d["evidence_class"]] or term["ledger"] != tx.get("ledger"):
            p.append(f"{d.get('evidence_id')}: terminal response does not confirm the declared status/ledger")
    return p


def _deployment_record(manifest: dict, plan: dict, explorer: Dict[str, str], plan_sha256: Optional[str] = None,
                       cfg=None, fixture: bool = False) -> dict:
    """Publishing a deployment commits to: plan version, network, run,
    commit (clean), installed bytes (= expected artifacts) and every step."""
    problems = mf.validate(manifest, plan=plan, plan_sha256=plan_sha256, cfg=cfg, run_id=manifest.get("run_id"), strict=True)
    if not fixture and (manifest.get("git") or {}).get("dirty") is not False:
        problems.append("real deployments must come from a clean git tree (D-09)")
    if (manifest.get("network") or {}).get("passphrase_sha256") != TESTNET_PASSPHRASE_SHA256:
        problems.append("manifest network is not Testnet")
    for role, c in (manifest.get("contracts") or {}).items():
        want = ((plan.get("contracts") or {}).get(role) or {}).get("expected") or {}
        if c.get("wasm_hash") and want.get("sha256") and c["wasm_hash"] != want["sha256"]:
            problems.append(f"contracts.{role}: installed wasm hash differs from the plan's expected artifact")
    if problems:
        raise EvidenceError("manifest inconsistent; refusing to publish its deployment:\n  - " + "\n  - ".join(problems))
    status = _stage_status(manifest, plan)  # validated above (strict + publication checks)
    contracts = {}
    if status != "not_deployed":
        for role, c in sorted((manifest.get("contracts") or {}).items()):
            if c.get("contract_id"):
                contracts[role] = {"contract_id": c["contract_id"], "wasm_hash": c.get("wasm_hash"),
                                   "explorer_url": _canonical(explorer, "contract", c["contract_id"])}
    return {"run_id": manifest["run_id"], "status": status,
            "manifest_sha256": sha256_text(json.dumps(manifest, sort_keys=True)), "contracts": contracts,
            "salt_namespace": manifest.get("salt_namespace"), "plan_sha256": (manifest.get("plan") or {}).get("sha256")}


def build_feed(spec: dict, evidence: List[dict], identities: dict, manifests: Optional[List[dict]], plan: Optional[dict],
               explorer: Dict[str, str], *, allow_fixtures: bool = False, error_map: Optional[dict] = None,
               generated_at: Optional[str] = None, plan_sha256: Optional[str] = None, cfg=None) -> dict:
    models = model_steps(spec)
    profiles = {sc["id"]: sc.get("profile", "testnet") for sc in spec["scenarios"]}
    problems: List[str] = []
    seen_ids, seen_slots = set(), set()
    for doc in evidence:
        eid = doc.get("evidence_id")
        problems += [f"{eid}: {x}" for x in validate_evidence(doc, allow_fixtures=allow_fixtures, error_map=error_map)]
        if not doc.get("scenario"):
            problems.append(f"{eid}: evidence without scenario/step cannot be published in the feed (orphan)")
            continue
        problems += [f"{eid}: {x}" for x in correspondence_problems(doc, models)]
        if eid in seen_ids:
            problems.append(f"{eid}: duplicate evidence_id")
        seen_ids.add(eid)
        sc = doc["scenario"]
        slot = (sc.get("id"), sc.get("step"), sc.get("attempt", 1), doc.get("evidence_class"))
        if slot in seen_slots:
            problems.append(f"{eid}: duplicate evidence for the same step, attempt and class")
        seen_slots.add(slot)
    deployments: Dict[str, dict] = {}
    for manifest in manifests or []:
        if plan is None:
            raise EvidenceError("a deploy plan is required to evaluate a manifest")
        rec = _deployment_record(manifest, plan, explorer, plan_sha256=plan_sha256, cfg=cfg,
                                 fixture=str(manifest.get("run_id", "")).startswith("fixture"))
        if rec["run_id"] in deployments:
            problems.append(f"manifest for run {rec['run_id']} given twice")
        deployments[rec["run_id"]] = rec
    by_scenario_run: Dict[str, set] = {}
    for doc in evidence:
        if doc.get("evidence_class") in NETWORK_CLASSES and doc.get("scenario"):
            eid, run_id = doc["evidence_id"], doc["provenance"].get("run_id")
            dep = deployments.get(run_id)
            if dep is None:
                problems.append(f"{eid}: no deployment manifest for run {run_id}")
                continue
            if dep["status"] not in ("verified", "bootstrapped"):
                problems.append(f"{eid}: deployment of run {run_id} is {dep['status']}, not verified")
            for role, c in ((doc.get("deployment") or {}).get("contracts") or {}).items():
                if dep["contracts"].get(role, {}).get("contract_id") != c.get("contract_id"):
                    problems.append(f"{eid}: deployment.contracts.{role} differs from the run manifest")
            if profiles.get(doc["scenario"]["id"]) == "local_only":
                problems.append(f"{eid}: scenario {doc['scenario']['id']} is local_only; network evidence is refused")
            by_scenario_run.setdefault(doc["scenario"]["id"], set()).add(run_id)
    for sid, runs in by_scenario_run.items():
        if len(runs) > 1:
            problems.append(f"scenario {sid}: network evidence from more than one run ({', '.join(sorted(runs))})")
    run_owner: Dict[str, str] = {}
    for sid, runs in sorted(by_scenario_run.items()):
        for r in runs:
            if r in run_owner and not r.startswith("fixture"):
                problems.append(f"run {r} serves scenarios {run_owner[r]} and {sid}: instances must be independent per scenario")
            run_owner.setdefault(r, sid)
    namespaces = [d["salt_namespace"] for d in deployments.values() if d.get("salt_namespace")]
    if len(namespaces) != len(set(namespaces)):
        problems.append("two deployment runs share a salt namespace (same instances)")
    if problems:
        raise EvidenceError("evidence cannot be published in the feed:\n  - " + "\n  - ".join(problems))

    by_step: Dict[tuple, List[dict]] = {}
    for doc in evidence:
        by_step.setdefault((doc["scenario"]["id"], doc["scenario"]["step"]), []).append(doc)
    run_users: Dict[str, List[str]] = {}
    for sid, runs in by_scenario_run.items():
        for r in runs:
            run_users.setdefault(r, []).append(sid)
    scenarios = []
    for scenario in spec["scenarios"]:
        steps = []
        for step in scenario["steps"]:
            model = models[(scenario["id"], step["n"])]
            feed_step = dict(static_step(step, model), evidence=[])
            for d in sorted(by_step.get((scenario["id"], step["n"]), []),
                            key=lambda d: (-d["scenario"].get("attempt", 1), -STRENGTH[d["evidence_class"]], d["evidence_id"])):
                tx = d.get("transaction") or {}
                sub = d.get("submission") or {}
                order = d.get("offchain_order") or {}
                rej = d["outcome"].get("rejection") or {}
                entry = {
                    "evidence_id": d["evidence_id"],
                    "evidence_class": d["evidence_class"],
                    "attempt": d["scenario"].get("attempt", 1),
                    "actor": d["operation"].get("actor"),
                    "mandate_id": d["operation"].get("mandate_id"),
                    "sequence": d["operation"].get("sequence", order.get("sequence")),
                    "result": d["outcome"]["result"],
                    "rejection_category": rej.get("category"),
                    "rejection_layer": rej.get("layer"),
                    "matches_expectation": None,
                    "state_matches_model": state_matches_model(d, model["trace"]),
                    "tx_hash": tx.get("hash") if d["evidence_class"] in TX_CLASSES else None,
                    "ledger": tx.get("ledger") if d["evidence_class"] in TX_CLASSES else None,
                    "submission_status": sub.get("status"),
                    "submission_tx_hash": sub.get("tx_hash"),
                    "signature_expiration_ledger": order.get("signature_expiration_ledger"),
                    "explorer_url": _canonical(explorer, "tx", tx["hash"]) if d["evidence_class"] in TX_CLASSES else None,
                    "state_after": (d.get("state") or {}).get("after") or None,
                    "fixture": d["fixture"],
                }
                entry["matches_expectation"] = _matches(entry, feed_step)
                feed_step["evidence"].append(entry)
            feed_step["observed"] = _observed(feed_step["evidence"])
            steps.append(feed_step)
        by_n = {s["n"]: s for s in steps}
        for s in steps:
            s["ordering_verified"] = _ordering(s, by_n)
            s["order_binding_verified"] = _order_binding(s, steps)
        runs = sorted(by_scenario_run.get(scenario["id"], set()))
        summary = _summarise(steps)
        scenarios.append({
            "id": scenario["id"],
            "title": scenario["title"],
            "gated": scenario.get("gated", True),
            "profile": scenario.get("profile", "testnet"),
            "run_id": runs[0] if runs else None,
            "isolation": None if not runs else ("dedicated_run" if len(run_users[runs[0]]) == 1 else "shared_run"),
            **summary,
            "expected_final": scenario.get("expected_final", {}),
            "steps": steps,
        })
    classes_present = sorted({d["evidence_class"] for d in evidence})
    contains_fixtures = any(d["fixture"] for d in evidence)
    feed = {
        "schema_version": FEED_SCHEMA,
        "generated_at": generated_at or now(),
        "producer": PRODUCER,
        "feed_kind": "empty" if not evidence else ("fixture" if contains_fixtures else "real"),
        "provenance_summary": _provenance_summary([e for s in scenarios for st in s["steps"] for e in st["evidence"]]),
        "network": {"name": "testnet", "passphrase_sha256": TESTNET_PASSPHRASE_SHA256},
        "deployments": [deployments[r] for r in sorted(deployments)],
        "actors": [
            {"role": i["role"], "display_name": i["display_name"], "address": None, "funding": i["funding"]}
            for i in identities.get("identities", [])
        ],
        "parameters": spec["parameters"],
        "scenarios": scenarios,
    }
    assert feed["provenance_summary"]["classes_present"] == classes_present
    problems = validate_feed(feed, allow_fixtures=allow_fixtures, explorer=explorer, spec=spec)
    if problems:
        raise EvidenceError("feed failed its own validation:\n  - " + "\n  - ".join(problems))
    return feed


def _provenance_summary(entries: List[dict]) -> dict:
    classes = sorted({e["evidence_class"] for e in entries})
    return {
        "classes_present": classes,
        "evidence_count": len(entries),
        "contains_network_evidence": any(c in NETWORK_CLASSES for c in classes),
        "contains_onchain_transactions": any(c in TX_CLASSES for c in classes),
        "contains_fixtures": any(e["fixture"] for e in entries),
    }


ENTRY_NULL_FIELDS = {
    # fields that must be null for classes that prove no inclusion
    "tx_hash", "ledger", "explorer_url",
}


PUBLIC_PROJECTION = "public_confirmed"


def public_projection(feed: dict) -> dict:
    """Restrict a validated technical feed to terminal confirmations
    (transaction_succeeded / transaction_failed) and recompute every derived
    field after the selection. With no confirmation the result is an empty feed.
    Facts that relied on dropped classes (e.g. the pre-signed order for C.5/D.4)
    become null = not demonstrated publicly."""
    out = copy.deepcopy(feed)
    out["projection"] = PUBLIC_PROJECTION
    for s in out["scenarios"]:
        for st in s["steps"]:
            st["evidence"] = [e for e in st["evidence"] if e["evidence_class"] in TX_CLASSES]
            st["observed"] = _observed(st["evidence"])
        by_n = {st["n"]: st for st in s["steps"]}
        for st in s["steps"]:
            st["ordering_verified"] = _ordering(st, by_n)
            st["order_binding_verified"] = _order_binding(st, s["steps"])
        s.update(_summarise(s["steps"], public=True))
        if not any(st["evidence"] for st in s["steps"]):
            s["run_id"] = s["isolation"] = None
    entries = [e for s in out["scenarios"] for st in s["steps"] for e in st["evidence"]]
    out["provenance_summary"] = _provenance_summary(entries)
    out["feed_kind"] = "empty" if not entries else ("fixture" if out["provenance_summary"]["contains_fixtures"] else "real")
    used = {s["run_id"] for s in out["scenarios"] if s["run_id"]}
    out["deployments"] = [d for d in out["deployments"] if d["run_id"] in used]
    return out


POINTER_SCHEMA = "mandate.testnet.feed-pointer/v1"
POINTER_KEYS = ("schema", "feed", "sha256", "bytes", "feed_kind", "projection", "generated_at")
POINTER_FEED_RE = re.compile(r"^feeds/feed\.v1\.([0-9a-f]{64})\.json$")
FEED_SCHEMA_VERSION = "mandate.testnet.feed/v1"


def _lock_for(directory: Path) -> Path:
    """Writer lock BESIDE the delivery directory: the served tree holds only
    current.json and feeds/ (no hidden files, Codex C)."""
    directory = Path(directory)
    return directory.parent / f".{directory.name}.writer.lock"


def deliver_feed(data, directory: Path, *, spec: Optional[dict] = None, allow_fixtures: bool = False) -> dict:
    """C-01 (approved). Content-addressed immutable feed plus an atomically
    replaced pointer; a reader sees the previous or the new feed, never a mix.

        <dir>/feeds/feed.v1.<sha256>.json   exact bytes, never rewritten
        <dir>/current.json                  {schema, feed, sha256, bytes, feed_kind, projection, generated_at}

    Digest and size are computed over the exact BYTES written. The feed must
    be a valid public projection before anything is written. One writer at a
    time (exclusive lock); each file goes through a unique temporary, fsync,
    rename and directory fsync; the pointer is written only after the content
    file is durable. Served path: public/testnet/ relative to the site root."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    feed = _decode_feed_bytes(raw)
    problems = validate_feed(feed, allow_fixtures=allow_fixtures, spec=spec, public=True)
    if problems:
        raise EvidenceError("refusing to deliver an invalid public feed:\n  - " + "\n  - ".join(problems[:10]))
    digest = hashlib.sha256(raw).hexdigest()
    directory = Path(directory)
    with durable.exclusive_writer(_lock_for(directory)):
        (directory / "feeds").mkdir(parents=True, exist_ok=True)
        target = directory / "feeds" / f"feed.v1.{digest}.json"
        if target.is_symlink():
            raise EvidenceError("content-addressed feed path is a symlink")
        if target.exists():
            if target.read_bytes() != raw:
                raise EvidenceError("content-addressed feed file exists with different bytes")
        else:
            durable.atomic_write_bytes(target, raw)
        pointer = {"schema": POINTER_SCHEMA, "feed": f"feeds/{target.name}", "sha256": digest, "bytes": len(raw),
                   "feed_kind": feed.get("feed_kind"), "projection": feed.get("projection"),
                   "generated_at": feed.get("generated_at")}
        durable.atomic_write_bytes(directory / "current.json", (json.dumps(pointer, indent=2) + "\n").encode("utf-8"))
    return pointer


def _decode_feed_bytes(raw: bytes) -> dict:
    try:
        text = raw.decode("utf-8")  # strict; a BOM is not JSON
        feed = json.loads(text)
    except (UnicodeDecodeError, ValueError) as exc:
        raise EvidenceError(f"feed bytes are not valid UTF-8 JSON ({exc.__class__.__name__})")
    if not isinstance(feed, dict):
        raise EvidenceError("feed must be a JSON object")
    return feed


def check_delivery(directory: Path, *, spec: Optional[dict] = None, allow_fixtures: bool = False) -> List[str]:
    """The consumer procedure: pointer -> exact path -> size and SHA-256 over
    the RAW bytes, before any UTF-8 decoding -> JSON -> exact agreement of
    generated_at, feed_kind and projection -> public validation. Fails closed."""
    directory = Path(directory)
    try:
        pointer = json.loads((directory / "current.json").read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return ["pointer current.json missing or invalid"]
    if not isinstance(pointer, dict) or pointer.get("schema") != POINTER_SCHEMA:
        return ["unknown pointer schema"]
    if tuple(sorted(pointer)) != tuple(sorted(POINTER_KEYS)):
        return ["pointer fields differ from mandate.testnet.feed-pointer/v1"]
    rel = pointer["feed"]
    m = POINTER_FEED_RE.match(rel) if isinstance(rel, str) else None
    if not m:
        return ["pointer names a file outside feeds/ or not content-addressed"]
    sha, size = pointer["sha256"], pointer["bytes"]
    if not (isinstance(sha, str) and len(sha) == 64 and set(sha) <= set("0123456789abcdef")):
        return ["pointer sha256 must be 64 lowercase hex"]
    if m.group(1) != sha:
        return ["pointer file name and sha256 disagree"]
    if not (isinstance(size, int) and not isinstance(size, bool) and size >= 0):
        return ["pointer bytes must be a non-negative integer"]
    target = directory / rel
    if target.is_symlink() or (target.exists() and not target.is_file()):
        return ["pointed feed is not a regular file"]
    try:
        raw = target.read_bytes()
    except OSError:
        return ["pointed feed file missing"]
    p = []
    if len(raw) != size:
        p.append("feed size differs from the pointer (raw bytes)")
    if hashlib.sha256(raw).hexdigest() != sha:
        p.append("feed digest differs from the pointer (raw bytes; refuse to display)")
    if p:
        return p
    try:
        feed = _decode_feed_bytes(raw)
    except EvidenceError as exc:
        return [str(exc)]
    for key in ("generated_at", "feed_kind", "projection"):
        if feed.get(key) != pointer[key] or type(feed.get(key)) is not type(pointer[key]):
            p.append(f"pointer {key} differs from the feed")
    if feed.get("schema_version") != FEED_SCHEMA_VERSION:
        p.append("feed schema_version is not mandate.testnet.feed/v1")
    if p:
        return p
    return validate_feed(feed, allow_fixtures=allow_fixtures, spec=spec, public=True)


def validate_feed(feed: dict, *, allow_fixtures: bool = False, explorer: Optional[Dict[str, str]] = None,
                  spec: Optional[dict] = None, public: bool = False) -> List[str]:
    """Structural (full JSON Schema) and semantic validation. Every derived
    value is recomputed from the facts in the feed and must agree; with `spec`,
    every specification fact must equal scenarios.v1.json; with `public`, only
    terminal confirmations may appear."""
    from .schemas import feed_schema

    p = schema_validate(feed, feed_schema())
    if p:
        return p
    try:
        return p + _semantic_problems(feed, allow_fixtures=allow_fixtures, explorer=explorer, spec=spec, public=public)
    except (KeyError, TypeError, ValueError, AttributeError, StopIteration) as exc:
        # A schema-valid document must never crash a consumer: refuse it.
        return p + [f"feed refused: internally inconsistent ({exc.__class__.__name__})"]


def _semantic_problems(feed: dict, *, allow_fixtures: bool, explorer: Optional[Dict[str, str]],
                       spec: Optional[dict], public: bool) -> List[str]:
    p: List[str] = []
    is_public = feed.get("projection") == PUBLIC_PROJECTION
    if public and not is_public:
        p.append("not a public projection (projection must be public_confirmed)")
    if spec is not None:
        p += spec_problems(feed, spec)
    explorer = explorer or {
        "tx": "https://stellar.expert/explorer/testnet/tx/{hash}",
        "contract": "https://stellar.expert/explorer/testnet/contract/{id}",
        "account": "https://stellar.expert/explorer/testnet/account/{id}",
    }
    entries_all = []
    deployments = {d["run_id"]: d for d in feed["deployments"]}
    if len(deployments) != len(feed["deployments"]):
        p.append("deployments: duplicate run_id")
    for d in feed["deployments"]:
        if (d["status"] == "not_deployed") != (not d["contracts"]):
            p.append(f"deployment {d['run_id']}: status {d['status']} contradicts its contracts")
        if d["status"] in ("deployed_unverified", "verified", "bootstrapped") and \
                sorted(d["contracts"]) != sorted(("demo_identity", "mandate_gate", "executor", "rwa_token")):
            p.append(f"deployment {d['run_id']}: a complete deployment lists the four roles")
        for role, c in d["contracts"].items():
            if not strkey.is_valid("contract", c["contract_id"]):
                p.append(f"deployment {d['run_id']}.{role}: invalid contract id")
            elif c["explorer_url"] != _canonical(explorer, "contract", c["contract_id"]):
                p.append(f"deployment {d['run_id']}.{role}: explorer_url is not canonical for its id")
    for s in feed["scenarios"]:
        sid = s["id"]
        has_network = False
        for step in s["steps"]:
            label = f"scenario {sid} step {step['n']}"
            if step["executable"] == (step["operation"] in OFFCHAIN_OPS):
                p.append(f"{label}: executable flag contradicts the operation")
            if (step["operation"] in OFFCHAIN_OPS) != (step["expected_result"] == "signed_offchain"):
                p.append(f"{label}: expected_result contradicts the operation")
            ids = [e["evidence_id"] for e in step["evidence"]]
            if len(ids) != len(set(ids)):
                p.append(f"{label}: duplicate evidence")
            for e in step["evidence"]:
                entries_all.append(e)
                cls = e["evidence_class"]
                if is_public and cls not in TX_CLASSES:
                    p.append(f"{label}: public projection carries non-terminal class {cls}")
                if s.get("profile") == "local_only" and cls in NETWORK_CLASSES:
                    p.append(f"{label}: scenario is local_only; network evidence not allowed")
                has_network = has_network or cls in NETWORK_CLASSES
                if e["result"] not in RESULTS_BY_CLASS[cls]:
                    p.append(f"{label}: {cls} cannot have result {e['result']}")
                if (e["result"] == "rejected") != (e["rejection_category"] is not None):
                    p.append(f"{label}: rejection_category only (and always) for rejected results")
                if cls in TX_CLASSES:
                    if not (e["tx_hash"] and e["ledger"]):
                        p.append(f"{label}: {cls} needs tx_hash and ledger")
                    elif e["explorer_url"] != _canonical(explorer, "tx", e["tx_hash"]):
                        p.append(f"{label}: explorer_url must be the canonical link of tx_hash")
                else:
                    for f in ENTRY_NULL_FIELDS:
                        if e[f] is not None:
                            p.append(f"{label}: {cls} must not carry {f} (no inclusion)")
                if cls in SUBMISSION_BY_CLASS:
                    if e["submission_status"] not in SUBMISSION_BY_CLASS[cls]:
                        p.append(f"{label}: {cls} requires a matching submission_status")
                elif e["submission_status"] is not None and cls not in TX_CLASSES:
                    p.append(f"{label}: {cls} must not carry a submission_status")
                if cls in NO_AFTER_STATE and e["state_after"] is not None:
                    p.append(f"{label}: {cls} cannot report a state after")
                if e["fixture"] and not feed["provenance_summary"]["contains_fixtures"]:
                    p.append("fixture evidence present but provenance_summary.contains_fixtures is false")
                if step["actor"] is not None and e["actor"] != step["actor"]:
                    p.append(f"{label}: evidence actor {e['actor']} is not the step actor {step['actor']}")
                if step["mandate_id"] is not None and e["mandate_id"] not in (None, step["mandate_id"]):
                    p.append(f"{label}: evidence mandate {e['mandate_id']} is not the step mandate")
                if step["sequence"] is not None and e["sequence"] not in (None, step["sequence"]):
                    p.append(f"{label}: evidence sequence {e['sequence']} is not the step sequence")
                if e["matches_expectation"] != _matches(e, step):
                    p.append(f"{label}: matches_expectation is not derived from result and expectation")
            if step["observed"] is not None and _entry_by_id(step, step["observed"]["evidence_id"]) is None:
                p.append(f"{label}: observed references an evidence entry that does not exist")
            if step["observed"] != _observed(step["evidence"]):
                p.append(f"{label}: observed is not the strongest latest evidence")
        by_n = {st["n"]: st for st in s["steps"]}
        for step in s["steps"]:
            if step["ordering_verified"] != _ordering(step, by_n):
                p.append(f"scenario {sid} step {step['n']}: ordering_verified is not derived from the ledgers")
            if step["order_binding_verified"] != _order_binding(step, s["steps"]):
                p.append(f"scenario {sid} step {step['n']}: order_binding_verified is not derived from the evidence")
        summary = _summarise(s["steps"], public=is_public)
        for key in ("status", "coverage", "expectation"):
            if s[key] != summary[key]:
                p.append(f"scenario {sid}: {key} is not derived from its steps ({s[key]} vs {summary[key]})")
        if has_network:
            if s["run_id"] not in deployments:
                p.append(f"scenario {sid}: network evidence without a listed deployment run")
            elif deployments[s["run_id"]]["status"] not in ("verified", "bootstrapped"):
                p.append(f"scenario {sid}: deployment run {s['run_id']} is not verified")
        elif s["run_id"] is not None or s["isolation"] is not None:
            p.append(f"scenario {sid}: run_id/isolation only apply to network evidence")
    summary = _provenance_summary(entries_all)
    if feed["provenance_summary"] != summary:
        p.append("provenance_summary is not derived from the evidence entries")
    kind = "empty" if not entries_all else ("fixture" if summary["contains_fixtures"] else "real")
    if feed["feed_kind"] != kind:
        p.append(f"feed_kind must be {kind}")
    if summary["contains_fixtures"] and not allow_fixtures:
        p.append("feed contains fixture evidence (refused unless explicitly allowed)")
    leaks = find_sensitive(feed)
    if leaks:
        p.append("sensitive data present at: " + ", ".join(leaks))
    return p
