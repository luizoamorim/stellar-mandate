"""Terminal confirmation and evidence collection (offline-testable).

A write is a fact only when getTransaction returns a TERMINAL status for the
exact transaction hash of the current attempt:

    SUCCESS   included in a ledger, applied           -> succeeded
    FAILED    included in a ledger, failed (fee paid)  -> failed_onchain
    NOT_FOUND not known (yet): never a proof of anything by itself

The CLI exit code is never treated as confirmation. Responses are sanitized,
canonicalised and hashed; the digest binds evidence to the response file kept
in the private run directory.

`gate_state_to_mandate` maps MandateGate State{spent, seq, revoked, last_corr}
to the evidence shape {consumed, sequence, revoked, last_corr}; a missing
Grant/State is an inconsistency, never a zero default (TASK-004 §3.1).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Callable, Dict, Optional

from . import strkey
from .errors import EvidenceError
from .sanitize import sanitize_obj

TERMINAL = ("SUCCESS", "FAILED")
STATUSES = ("SUCCESS", "FAILED", "NOT_FOUND")


def canonical_response(resp: dict) -> tuple:
    clean, _ = sanitize_obj(resp)
    text = json.dumps(clean, sort_keys=True, separators=(",", ":"))
    return clean, hashlib.sha256(text.encode("utf-8")).hexdigest()


RECORD_SCHEMA = "mandate.testnet.confirmation/v1"


def terminal_from_response(resp, tx_hash: Optional[str]) -> Dict[str, object]:
    """Validate a getTransaction result and bind it to `tx_hash`.

    A terminal status (SUCCESS/FAILED) is only accepted when the response
    itself names the transaction (`txHash`) and that name is the requested
    hash: an archived response must be re-verifiable on its own (Codex B
    Phase 2 §5, P0). NOT_FOUND claims nothing and is bound by the request."""
    if not isinstance(resp, dict):
        raise EvidenceError("getTransaction response must be a JSON object")
    status = resp.get("status")
    if status not in STATUSES:
        raise EvidenceError(f"getTransaction status {status!r} is not one of {STATUSES}")
    if tx_hash is not None and not strkey.HEX64_RE.match(str(tx_hash)):
        raise EvidenceError("transaction hash must be 64 lowercase hex")
    reported = resp.get("txHash")
    if reported is not None and reported != tx_hash:
        raise EvidenceError("getTransaction txHash differs from the transaction of this attempt")
    if status in TERMINAL and reported is None:
        raise EvidenceError("terminal response does not name its transaction (txHash): binding not demonstrable")
    latest = resp.get("latestLedger")
    if not (isinstance(latest, int) and not isinstance(latest, bool) and latest > 0):
        raise EvidenceError("getTransaction response lacks a positive latestLedger")
    ledger = resp.get("ledger")
    if status in TERMINAL:
        if not (isinstance(ledger, int) and not isinstance(ledger, bool) and ledger > 0):
            raise EvidenceError(f"{status} response lacks a positive inclusion ledger")
        if ledger > latest:
            raise EvidenceError("inclusion ledger is newer than latestLedger")
    elif ledger is not None:
        raise EvidenceError("NOT_FOUND response cannot carry an inclusion ledger")
    _, digest = canonical_response(resp)
    return {"status": status, "tx_hash": tx_hash, "ledger": ledger if status in TERMINAL else None,
            "latest_ledger": latest, "response_sha256": digest}


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def build_record(*, run_id: str, step: str, attempt: int, network: dict, tx_hash: str, hash_source: str,
                 response: dict, bound_by: str) -> dict:
    """Canonical binding of ONE attempt to ONE terminal answer: run, step,
    attempt, network, the request (getTransaction{hash}) and the sanitized
    response. Its digest is what the manifest and the evidence cite."""
    clean, response_sha = canonical_response(response)
    record = {
        "schema": RECORD_SCHEMA,
        "run_id": run_id, "step": step, "attempt": attempt,
        "network": {"passphrase_sha256": network.get("passphrase_sha256"), "rpc_host": network.get("rpc_host")},
        "request": {"method": "getTransaction", "params": {"hash": tx_hash}},
        "hash_source": hash_source, "bound_by": bound_by,
        "response": clean, "response_sha256": response_sha,
    }
    record["record_sha256"] = _digest({k: v for k, v in record.items() if k != "record_sha256"})
    return record


def verify_record(record, *, run_id: str, step: str, attempt: int, network: dict, tx_hash: Optional[str],
                  status: str, ledger: Optional[int]) -> list:
    """Every link of the chain, re-checked from the record alone."""
    if not isinstance(record, dict):
        return ["confirmation record missing"]
    p = []
    if record.get("schema") != RECORD_SCHEMA:
        p.append("confirmation record schema")
    if record.get("record_sha256") != _digest({k: v for k, v in record.items() if k != "record_sha256"}):
        p.append("confirmation record digest mismatch")
    for key, want in (("run_id", run_id), ("step", step), ("attempt", attempt)):
        if record.get(key) != want:
            p.append(f"confirmation record {key} is {record.get(key)!r}, expected {want!r}")
    net = record.get("network") or {}
    if net.get("passphrase_sha256") != network.get("passphrase_sha256") or net.get("rpc_host") != network.get("rpc_host"):
        p.append("confirmation record network differs from the run")
    req = ((record.get("request") or {}).get("params") or {}).get("hash")
    if not tx_hash or req != tx_hash:
        p.append("confirmation request hash differs from the attempt's transaction")
    if record.get("hash_source") != "cli_output":
        p.append("transaction hash was not printed by the CLI for this attempt (no independent proof)")
    resp = record.get("response")
    if not isinstance(resp, dict) or canonical_response(resp)[1] != record.get("response_sha256"):
        p.append("confirmation response digest mismatch")
        return p
    try:
        term = terminal_from_response(resp, tx_hash)
    except EvidenceError as exc:
        return p + [f"confirmation response invalid: {exc}"]
    if term["status"] != status:
        p.append(f"confirmation status {term['status']}, expected {status}")
    if ledger is not None and term["ledger"] != ledger:
        p.append("confirmation ledger differs from the recorded ledger")
    return p


def store_record(directory: Path, record: dict) -> str:
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{record['record_sha256']}.json"
    path.write_text(json.dumps(record, sort_keys=True, indent=1), encoding="utf-8")
    path.chmod(0o600)
    return record["record_sha256"]


def store_response(directory: Path, resp: dict) -> str:
    clean, digest = canonical_response(resp)
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / f"{digest}.json"
    path.write_text(json.dumps(clean, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    path.chmod(0o600)
    return digest


def poll(confirmer: Callable[[str], dict], tx_hash: str, attempts: int, sleep: Callable[[float], None],
         interval: float) -> dict:
    """Ask for the terminal status a bounded number of times. The last answer
    (possibly NOT_FOUND) is returned; exceptions propagate as uncertainty."""
    resp = None
    for i in range(max(1, attempts)):
        resp = confirmer(tx_hash)
        if isinstance(resp, dict) and resp.get("status") in TERMINAL:
            return resp
        if i + 1 < attempts:
            sleep(interval)
    return resp


def rpc_confirmer(cfg) -> Callable[[str], dict]:
    from .rpc import call

    return lambda tx_hash: call(cfg, "getTransaction", {"hash": tx_hash})


def gate_state_to_mandate(mandate_id: str, state) -> dict:
    if state is None:
        raise EvidenceError(f"State({mandate_id}) absent: inconsistency, never read as zero")
    if not isinstance(state, dict) or not {"spent", "seq", "revoked", "last_corr"} <= set(state):
        raise EvidenceError("State must carry spent, seq, revoked and last_corr")
    return {"id": mandate_id, "consumed": str(int(state["spent"])), "sequence": int(state["seq"]),
            "revoked": bool(state["revoked"]), "last_corr": str(int(state["last_corr"]))}
