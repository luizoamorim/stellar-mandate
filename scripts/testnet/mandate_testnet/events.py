"""Offline ingestion of MandateGate events, schema v = 1 (package v2 / task-005).

NOT the laboratory indexer of the Rust tests (harness.rs, Codex A R1-02).
Phase 2 R2 answers F-03 (Codex A) as specified by Codex B R1 final §6;
Phase 2 R3 closes F-03-R2 (Codex B R2 commit review §4).

Acceptance of ONE event (`decode`): a `contract` event emitted in a successful
call by the EXACT Gate address, on the source's network, inside a transaction
whose terminal SUCCESS is proven by a FULLY validated manifest (plan, plan
digest, network, run, manifest digest; `confirmed_from_manifest`), with the
same inclusion ledger; topics [Symbol(name), U32(id)], a map with exactly the
documented keys/types and v == 1. Identity = (network, Gate, tx hash, original
event id).

Consistency of the STORE (`Ingestor`), one durable unit per (network, Gate):

* one checkpoint file per source (`source_path`); a store for another network
  or Gate is refused; several sources can be ingested interleaved;
* a page is applied to a temporary copy of the state and committed whole or
  not at all. A conflict or an inconsistent page leaves memory AND disk
  exactly as before. A storage failure BEFORE the file is replaced does too;
  a failure AFTER the replacement (e.g. the directory fsync) leaves the NEW
  state on disk and the old one in memory: the instance is then INVALIDATED
  and must `reload()` before any further use (F-03-R2, control B);
* the whole update runs under the writer lock and starts by re-reading the
  checkpoint actually persisted: existence, schema, network, Gate,
  generation, cursor, state digest and the byte digest must equal the base
  this instance holds. An update built on an older state (another instance
  committed meanwhile, the file disappeared or was replaced) is refused,
  nothing is written and the instance must `reload()` (F-03-R2, control A);
* cursors are OPAQUE: never ordered, parsed or compared except for equality.
  A page names the cursor it continues from (`from_cursor`); it must equal
  the stored cursor (and `expected_generation`, when given, the stored
  generation). A stale or out-of-order page is refused without moving the
  cursor backwards. Re-delivering the last committed page (crash after the
  commit, before the caller learned it) is recognised and idempotent;
* events are ordered by (ledger, arrival ordinal), never by the event id
  string; within a page ledgers must not decrease and a NEW event older than
  the committed history is refused (gap);
* accepted events (with their raw form), rejections (deduplicated, with
  reason and original position), cursor, generation, last page and the digest
  of the proofs used are persisted TOGETHER (durable.atomic_write_bytes under
  durable.exclusive_writer) with a digest of the whole state;
* the same identity with different content is a conflict: nothing is
  committed, the previous checkpoint stays, resolution is required;
* on restore every stored event is re-decoded against the CURRENT proofs and
  must yield the same record; the state digest must match.

`reconcile` confronts the history with the views grant/state (one issued with
the Grant's expires, contiguous seq_after 1..seq, sum = spent, revoked iff
State.revoked with seq, nothing after the revocation); unresolved rejections
of events emitted by the Gate itself block reconciliation.

Input format: RPC getEvents with xdrFormat=json (`contractId`, `txHash`,
`ledger`, `id`, `type`, `inSuccessfulContractCall`, `topicJson`, `valueJson`).
Field names, the i128 JSON form and the id/cursor format are to be confirmed
on the first authorised read (I-03); nothing here depends on the id format.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from . import durable, strkey
from .errors import EvidenceError

SCHEMA_VERSION = 1
EVENT_FIELDS = {
    "mandate_issued": {"v": "u32", "expires": "u32"},
    "mandate_revoked": {"v": "u32", "seq": "u32"},
    "mandate_executed": {"v": "u32", "seq_after": "u32", "amount": "i128"},
}
CHECKPOINT_SCHEMA = "mandate.testnet.events-checkpoint/v2"
HEX64 = set("0123456789abcdef")


class EventConflict(EvidenceError):
    """Same event identity, different content: requires resolution."""


class StaleCheckpoint(EvidenceError):
    """The persisted checkpoint is not the base of this instance; reload() required."""


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _sha(obj) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def manifest_digest(manifest: dict) -> str:
    """Same digest the published deployment record commits to (evidence._deployment_record)."""
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode("utf-8")).hexdigest()


def proofs_digest(confirmed: Dict[str, int]) -> str:
    return _sha(sorted(confirmed.items()))


def _scalar(val, kind: str):
    if not isinstance(val, dict) or len(val) != 1 or kind not in val:
        raise EvidenceError(f"expected ScVal {kind}, got {json.dumps(val)[:60]}")
    raw = val[kind]
    if kind == "symbol":
        if not isinstance(raw, str):
            raise EvidenceError("symbol must be a string")
        return raw
    if kind == "u32":
        if not (isinstance(raw, int) and not isinstance(raw, bool) and 0 <= raw < 2 ** 32):
            raise EvidenceError("u32 out of range")
        return raw
    if kind == "i128":
        if isinstance(raw, dict) and set(raw) == {"hi", "lo"}:
            value = (int(raw["hi"]) << 64) | int(raw["lo"])
        elif isinstance(raw, (str, int)) and not isinstance(raw, bool) and str(raw).lstrip("-").isdigit():
            value = int(raw)
        else:
            raise EvidenceError("i128 must be a decimal string, an integer or {hi, lo}")
        if not -(2 ** 127) <= value < 2 ** 127:
            raise EvidenceError("i128 out of range")
        return value
    raise EvidenceError(f"unsupported ScVal {kind}")


def decode(event: dict, *, network_sha256: str, gate_id: str, confirmed: Dict[str, int]) -> Optional[dict]:
    """Normalised Gate event, or None for a non-mandate event of another
    contract. Raises EvidenceError for anything that claims to be a mandate
    event but does not meet every condition."""
    if not isinstance(event, dict):
        raise EvidenceError("event must be an object")
    topics = event.get("topicJson")
    name = None
    if isinstance(topics, list) and topics:
        try:
            name = _scalar(topics[0], "symbol")
        except EvidenceError:
            name = None
    contract = event.get("contractId")
    if name not in EVENT_FIELDS:
        if contract == gate_id:
            raise EvidenceError(f"unexpected event {name!r} from the Gate")
        return None
    if contract != gate_id:
        raise EvidenceError(f"{name} emitted by {str(contract)[:10]}..., not the expected Gate (spoofed or foreign)")
    if event.get("type") != "contract":
        raise EvidenceError(f"{name}: event type must be 'contract' (diagnostic/system events are never history)")
    if event.get("inSuccessfulContractCall") is not True:
        raise EvidenceError(f"{name}: not emitted in a successful contract call")
    if event.get("network_passphrase_sha256", network_sha256) != network_sha256:
        raise EvidenceError(f"{name}: event of another network")
    tx = event.get("txHash")
    ledger = event.get("ledger")
    if tx not in confirmed:
        raise EvidenceError(f"{name}: transaction {str(tx)[:12]} has no proven terminal SUCCESS")
    if confirmed[tx] != ledger:
        raise EvidenceError(f"{name}: event ledger {ledger} differs from the confirmed inclusion ledger {confirmed[tx]}")
    eid = event.get("id")
    if not isinstance(eid, str) or not eid:
        raise EvidenceError(f"{name}: missing original event id")
    if len(topics) != 2:
        raise EvidenceError(f"{name}: topics must be [name, id]")
    mid = _scalar(topics[1], "u32")
    value = event.get("valueJson")
    if not isinstance(value, dict) or set(value) != {"map"} or not isinstance(value["map"], list):
        raise EvidenceError(f"{name}: data must be a map")
    data = {}
    for entry in value["map"]:
        if not isinstance(entry, dict) or set(entry) != {"key", "val"}:
            raise EvidenceError(f"{name}: malformed map entry")
        key = _scalar(entry["key"], "symbol")
        if key in data:
            raise EvidenceError(f"{name}: duplicate data key {key}")
        expected = EVENT_FIELDS[name].get(key)
        if expected is None:
            raise EvidenceError(f"{name}: unexpected data key {key}")
        data[key] = _scalar(entry["val"], expected)
    if set(data) != set(EVENT_FIELDS[name]):
        raise EvidenceError(f"{name}: data keys {sorted(data)} != {sorted(EVENT_FIELDS[name])}")
    if data["v"] != SCHEMA_VERSION:
        raise EvidenceError(f"{name}: unsupported event schema v={data['v']} (only v={SCHEMA_VERSION})")
    return {"key": [network_sha256, gate_id, tx, eid], "name": name, "id": mid, "ledger": ledger, "tx_hash": tx,
            "event_id": eid, "data": {k: (str(v) if k == "amount" else v) for k, v in data.items() if k != "v"}}


def order_key(rec: dict) -> Tuple[int, int]:
    """(ledger, arrival ordinal): the opaque event id is never ordered."""
    return (rec["ledger"], rec["ordinal"])


def source_path(directory: Path, network_sha256: str, gate_id: str) -> Path:
    return Path(directory) / f"events.{network_sha256[:16]}.{gate_id}.json"


def _raw_identity(raw) -> list:
    if isinstance(raw, dict):
        return [raw.get("contractId"), raw.get("txHash"), raw.get("id")]
    return ["non-object", _sha(raw)]


class Ingestor:
    """Idempotent, resumable, single-writer ingestion for ONE (network, Gate)."""

    def __init__(self, directory: Path, *, network_sha256: str, gate_id: str, confirmed: Dict[str, int]):
        if not (isinstance(network_sha256, str) and len(network_sha256) == 64 and set(network_sha256) <= HEX64):
            raise EvidenceError("network_sha256 must be 64 lowercase hex")
        if not strkey.is_valid("contract", gate_id):
            raise EvidenceError("expected Gate id is not a contract strkey")
        self.directory = Path(directory)
        self.network_sha256, self.gate_id, self.confirmed = network_sha256, gate_id, dict(confirmed)
        self.path = source_path(self.directory, network_sha256, gate_id)
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        self._invalid: Optional[str] = None
        self._state, self._base = self._read_disk()

    # -- validity ----------------------------------------------------------
    @property
    def state(self) -> dict:
        self._require_valid()
        return self._state

    def _require_valid(self) -> None:
        if self._invalid:
            raise StaleCheckpoint(f"events instance invalidated ({self._invalid}); call reload() before any further use")

    def _invalidate(self, reason: str) -> None:
        self._invalid = reason

    def reload(self) -> None:
        """Re-read and fully revalidate the persisted checkpoint (after a
        divergence or a storage failure). Memory is replaced only on success."""
        state, base = self._read_disk()
        self._state, self._base, self._invalid = state, base, None

    def _read_disk(self) -> Tuple[dict, Optional[str]]:
        """(state, base) where base is the SHA-256 of the checkpoint bytes, or
        None when no checkpoint exists yet."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return self._empty(), None
        except OSError as exc:
            raise EvidenceError(f"events checkpoint unreadable ({exc.__class__.__name__}); restore it, never guess")
        return self._load(raw), hashlib.sha256(raw).hexdigest()

    def _verify_base(self) -> None:
        """Under the writer lock: the persisted checkpoint must be exactly the
        base of this instance. Any difference invalidates the instance."""
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            raw = None
        except OSError as exc:
            self._invalidate("checkpoint unreadable under the lock")
            raise StaleCheckpoint(f"events checkpoint unreadable under the lock ({exc.__class__.__name__}); reload() required")
        problem = None
        if raw is None:
            if self._base is not None:
                problem = "the persisted checkpoint disappeared"
        elif self._base is None:
            problem = "a checkpoint was created by another writer"
        else:
            try:
                disk = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                disk = None
            mem = self._state
            if not isinstance(disk, dict):
                problem = "the persisted checkpoint is unreadable"
            else:
                for field in ("schema", "network_sha256", "gate_id", "generation", "cursor"):
                    if disk.get(field) != mem.get(field):
                        problem = f"persisted {field} differs from this instance"
                        break
                else:
                    if disk.get("state_sha256") != _sha(mem):
                        problem = "persisted state digest differs from this instance"
                    elif hashlib.sha256(raw).hexdigest() != self._base:
                        problem = "the persisted checkpoint changed"
        if problem:
            self._invalidate(problem)
            raise StaleCheckpoint(f"{problem} since this instance loaded it (stale base, generation "
                                  f"{self._state['generation']}, cursor {self._state['cursor']!r}); nothing written, "
                                  "reload() required")

    # -- persistence -------------------------------------------------------
    def _empty(self) -> dict:
        return {"schema": CHECKPOINT_SCHEMA, "network_sha256": self.network_sha256, "gate_id": self.gate_id,
                "generation": 0, "cursor": None, "last_page": None, "next_ordinal": 0,
                "proofs_sha256": proofs_digest(self.confirmed), "events": [], "rejections": []}

    def _load(self, raw: bytes) -> dict:
        try:
            state = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise EvidenceError(f"events checkpoint unreadable ({exc.__class__.__name__}); restore it, never guess")
        if not isinstance(state, dict) or state.get("schema") != CHECKPOINT_SCHEMA:
            raise EvidenceError("events checkpoint has an unknown schema")
        if state.get("network_sha256") != self.network_sha256 or state.get("gate_id") != self.gate_id:
            raise EvidenceError("checkpoint belongs to another network/contract")
        digest = state.pop("state_sha256", None)
        if digest != _sha(state):
            raise EvidenceError("events checkpoint digest mismatch (tampered or partially written)")
        ordinals = [e.get("ordinal") for e in state["events"]]
        if len(set(ordinals)) != len(ordinals) or any(not isinstance(o, int) or o >= state["next_ordinal"] for o in ordinals):
            raise EvidenceError("events checkpoint ordinals inconsistent")
        for stored in state["events"]:  # revalidate every proof against the CURRENT manifest proofs
            try:
                fresh = decode(stored["raw"], network_sha256=self.network_sha256, gate_id=self.gate_id, confirmed=self.confirmed)
            except EvidenceError as exc:
                raise EvidenceError(f"stored event {stored.get('event_id')} no longer proven on restore: {exc}")
            if fresh is None or any(fresh[k] != stored[k] for k in fresh):
                raise EvidenceError(f"stored event {stored.get('event_id')} differs from its raw form")
        return state

    def _commit(self, state: dict) -> None:
        """Called with the writer lock held and the base verified."""
        state = dict(state, proofs_sha256=proofs_digest(self.confirmed))
        body = dict(state, state_sha256=_sha(state))
        data = (json.dumps(body, indent=1, sort_keys=True) + "\n").encode("utf-8")
        try:
            durable.atomic_write_bytes(self.path, data, 0o600)
        except BaseException:
            # Did the replacement happen? Only an exact match with the base
            # proves the disk still holds what memory reflects.
            try:
                now = hashlib.sha256(self.path.read_bytes()).hexdigest()
            except FileNotFoundError:
                now = None
            except OSError:
                now = "unreadable"
            if now != self._base:
                self._invalidate("storage failed after the checkpoint was replaced")
            raise
        self._state, self._base = state, hashlib.sha256(data).hexdigest()  # memory advances only after the durable commit

    # -- ingestion ---------------------------------------------------------
    def ingest_page(self, page: Iterable[dict], *, from_cursor: Optional[str], next_cursor: Optional[str],
                    expected_generation: Optional[int] = None) -> dict:
        page = list(page)
        self._require_valid()
        self.directory.mkdir(parents=True, exist_ok=True)
        with durable.exclusive_writer(self.lock_path):
            self._verify_base()
            return self._ingest_locked(page, from_cursor, next_cursor, expected_generation)

    def _ingest_locked(self, page: List[dict], from_cursor: Optional[str], next_cursor: Optional[str],
                       expected_generation: Optional[int]) -> dict:
        st = self._state
        digest = _sha([from_cursor, next_cursor, page])
        last = st.get("last_page")
        if last and last["from_cursor"] == from_cursor and last["page_sha256"] == digest and st["cursor"] == next_cursor:
            return {"added": 0, "duplicates": len(page), "rejected": 0, "generation": st["generation"], "replayed": True}
        if from_cursor != st["cursor"]:
            raise EvidenceError("page does not continue from the stored cursor (stale, replayed or out of order); "
                                "cursor unchanged")
        if expected_generation is not None and expected_generation != st["generation"]:
            raise EvidenceError(f"checkpoint generation {st['generation']} != expected {expected_generation}; cursor unchanged")
        work = copy.deepcopy(st)
        by_key = {_canon(e["key"]): e for e in work["events"]}
        rejections = {_canon([r["identity"], r["reason"]]): r for r in work["rejections"]}
        max_ledger = max((e["ledger"] for e in work["events"]), default=None)
        prev_ledger, added, dups, rejected = None, 0, 0, 0
        for index, raw in enumerate(page):
            ledger = raw.get("ledger") if isinstance(raw, dict) else None
            if isinstance(ledger, int) and not isinstance(ledger, bool):
                if prev_ledger is not None and ledger < prev_ledger:
                    raise EvidenceError(f"page not ordered by ledger at index {index}; nothing committed")
                prev_ledger = ledger
            try:
                rec = decode(raw, network_sha256=self.network_sha256, gate_id=self.gate_id, confirmed=self.confirmed)
            except EvidenceError as exc:
                ident = _raw_identity(raw)
                k = _canon([ident, str(exc)])
                if k in rejections:
                    rejections[k]["count"] += 1
                else:
                    rejections[k] = {"identity": ident, "reason": str(exc), "ledger": ledger, "from_cursor": from_cursor,
                                     "index": index, "from_gate": isinstance(raw, dict) and raw.get("contractId") == self.gate_id,
                                     "count": 1, "superseded": False}
                rejected += 1
                continue
            if rec is None:
                continue
            k = _canon(rec["key"])
            known = by_key.get(k)
            if known is not None:
                if any(known[f] != rec[f] for f in rec):
                    raise EventConflict(f"event {rec['event_id']} re-delivered with different content; "
                                        "previous checkpoint kept, resolution required")
                dups += 1
                continue
            if max_ledger is not None and rec["ledger"] < max_ledger:
                raise EvidenceError(f"new event {rec['event_id']} older than the committed history (gap); nothing committed")
            rec["ordinal"] = work["next_ordinal"]
            rec["raw"] = raw
            work["next_ordinal"] += 1
            by_key[k] = rec
            for r in rejections.values():
                if r["identity"] == _raw_identity(raw):
                    r["superseded"] = True
            added += 1
        work["events"] = sorted(by_key.values(), key=order_key)
        work["rejections"] = sorted(rejections.values(), key=lambda r: _canon([r["identity"], r["reason"]]))
        work["cursor"] = next_cursor
        work["generation"] += 1
        work["last_page"] = {"from_cursor": from_cursor, "next_cursor": next_cursor, "page_sha256": digest}
        self._commit(work)
        return {"added": added, "duplicates": dups, "rejected": rejected, "generation": work["generation"], "replayed": False}

    def events(self) -> List[dict]:
        return [{k: v for k, v in e.items() if k != "raw"} for e in self.state["events"]]

    def rejections(self) -> List[dict]:
        return [dict(r) for r in self.state["rejections"]]

    @property
    def cursor(self):
        return self.state["cursor"]

    @property
    def generation(self) -> int:
        return self.state["generation"]

    @classmethod
    def from_manifest(cls, directory: Path, manifest: dict, *, plan: dict, plan_sha256: str, network_sha256: str,
                      run_id: str, manifest_sha256: str) -> "Ingestor":
        """Operational entry point: proofs AND the Gate address come from a
        fully validated manifest; nothing is trusted before that."""
        confirmed = confirmed_from_manifest(manifest, plan, plan_sha256=plan_sha256, network_sha256=network_sha256,
                                            run_id=run_id, manifest_sha256=manifest_sha256)
        gate = ((manifest.get("contracts") or {}).get("mandate_gate") or {}).get("contract_id")
        if not gate:
            raise EvidenceError("manifest has no deployed Gate")
        return cls(directory, network_sha256=network_sha256, gate_id=gate, confirmed=confirmed)


def reconcile(events: List[dict], grants: Dict[int, dict], states: Dict[int, dict],
              rejections: Optional[List[dict]] = None) -> List[str]:
    """Event history versus the contract views (grant(id), state(id))."""
    p: List[str] = []
    for r in rejections or []:
        if r.get("from_gate") and not r.get("superseded"):
            p.append(f"unresolved rejected Gate event {r['identity']}: {r['reason']}")
    ids = sorted(set(grants) | set(states) | {e["id"] for e in events})
    for mid in ids:
        hist = sorted((e for e in events if e["id"] == mid), key=order_key)
        grant, state = grants.get(mid), states.get(mid)
        if grant is None or state is None:
            p.append(f"mandate {mid}: grant/state view missing (never read as zero)")
            continue
        issued = [e for e in hist if e["name"] == "mandate_issued"]
        if len(issued) != 1:
            p.append(f"mandate {mid}: {len(issued)} mandate_issued events (exactly one expected)")
        elif hist[0] is not issued[0]:
            p.append(f"mandate {mid}: events before mandate_issued")
        if issued and int(issued[0]["data"]["expires"]) != int(grant["expires"]):
            p.append(f"mandate {mid}: issued.expires differs from Grant.expires")
        executed = [e for e in hist if e["name"] == "mandate_executed"]
        seqs = [int(e["data"]["seq_after"]) for e in executed]
        if seqs != list(range(1, int(state["seq"]) + 1)):
            p.append(f"mandate {mid}: seq_after {seqs} is not 1..{state['seq']} without gaps")
        if sum(int(e["data"]["amount"]) for e in executed) != int(state["spent"]):
            p.append(f"mandate {mid}: sum of executed amounts differs from State.spent")
        revoked = [e for e in hist if e["name"] == "mandate_revoked"]
        if bool(revoked) != bool(state["revoked"]) or len(revoked) > 1:
            p.append(f"mandate {mid}: mandate_revoked events {len(revoked)} vs State.revoked {state['revoked']}")
        if revoked:
            r = revoked[0]
            if int(r["data"]["seq"]) != int(state["seq"]):
                p.append(f"mandate {mid}: revoked.seq differs from State.seq")
            if any(order_key(e) > order_key(r) for e in executed):
                p.append(f"mandate {mid}: execution after revocation")
    return p


def confirmed_from_manifest(manifest: dict, plan: dict, *, plan_sha256: str, network_sha256: str, run_id: str,
                            manifest_sha256: str) -> Dict[str, int]:
    """tx hash -> inclusion ledger of writes whose terminal SUCCESS is proven.
    FULL validation first (Codex B R1 final §4): strict profile against the
    plan and its digest, the network, the run id and the manifest digest the
    deployment record committed to. Any problem refuses the whole manifest."""
    from . import manifest as mf

    problems = mf.validate(manifest, plan=plan, plan_sha256=plan_sha256, run_id=run_id, strict=True)
    if (manifest.get("network") or {}).get("passphrase_sha256") != network_sha256:
        problems.append("manifest network differs from the event source network")
    if manifest_digest(manifest) != manifest_sha256:
        problems.append("manifest digest differs from the committed deployment record")
    if problems:
        raise EvidenceError("manifest proofs invalid; no event can be trusted:\n  - " + "\n  - ".join(problems))
    out = {}
    for s in manifest.get("steps", []):
        if s.get("network") == "write" and s.get("status") == "succeeded":
            out[s["outputs"]["tx_hash"]] = s["outputs"]["ledger"]
    return out
