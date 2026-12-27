"""Deployment manifest: durable, atomically written run state used for resume.

Step lifecycle:
    pending -> running -> succeeded
                       -> failed          (command failed and could not have
                                           submitted: offline/read step, or the
                                           binary never started)
            running (found on resume) -> unknown   (network write whose attempt
                                                    may have been submitted:
                                                    reconcile)
                                      -> pending   (offline / read-only, or a
                                                    write attempt durably marked
                                                    submission=not_started: rerun)
    unknown -> succeeded       reconcile: confirmed in a ledger, result success
            -> failed_onchain  reconcile: confirmed in a ledger, result failure
            -> pending         reconcile: provably never submitted
    blocked: plan declares a pending dependency; never executed.

Every attempt is kept in `attempts_log` (R1, P0 "manifest"): start/finish,
exit code, transaction hash when the CLI printed one, and how an uncertain
outcome was resolved. Write attempts also carry `submission` (not_started ->
started, persisted before the CLI is spawned; I-04 recovery).

`acknowledged_unknown` (binding attempt/v1) names the exact attempts of OTHER
runs this run proceeded despite; `abandoned` marks a run that never writes or
resumes again (it resolves nothing).
"""

from __future__ import annotations

import contextlib
import datetime as _dt
import hashlib
import json
import os
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from . import PRODUCER
from . import strkey
from .artifacts import verify as verify_artifacts
from .config import NetworkConfig
from .errors import ManifestError
from .sanitize import find_sensitive

SCHEMA = "mandate.testnet.manifest/v1"
STATES = ("pending", "running", "succeeded", "failed", "unknown", "failed_onchain", "blocked")
STARTED_WRITE_STATES = ("running", "succeeded", "failed", "unknown", "failed_onchain")


def now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def network_fingerprint(cfg: NetworkConfig) -> dict:
    return {
        "name": cfg.name,
        "passphrase_sha256": sha256_text(cfg.passphrase),
        "rpc_host": cfg.rpc_host,
    }


def new_manifest(run_id: str, plan: dict, plan_sha256: str, plan_path: str, cfg: NetworkConfig, git: dict,
                 deployer: Optional[str] = None, toolchain: Optional[dict] = None,
                 salt_namespace: Optional[str] = None, parameters: Optional[dict] = None) -> dict:
    steps = []
    for step in plan["steps"]:
        steps.append(
            {
                "id": step["id"],
                "kind": step["kind"],
                "network": step.get("network", "none"),
                "depends_on": list(step.get("depends_on", [])),
                "status": "blocked" if step.get("blocked_by") else "pending",
                "blocked_by": list(step.get("blocked_by", [])),
                "attempts": 0,
                "attempts_log": [],
                "started_at": None,
                "finished_at": None,
                "outputs": {},
                "error": None,
                "command": None,
            }
        )
    stamp = now()
    return {
        "schema_version": SCHEMA,
        "run_id": run_id,
        "producer": PRODUCER,
        "created_at": stamp,
        "updated_at": stamp,
        "plan": {"path": plan_path, "sha256": plan_sha256, "phase": plan.get("phase")},
        "network": network_fingerprint(cfg),
        "git": {"commit": git.get("commit"), "dirty": bool(git.get("dirty"))},
        "deployer": {"address": deployer, "confirmed_at": None},
        "toolchain": dict(toolchain or {}),
        "salt_namespace": salt_namespace,
        "parameters": dict(parameters or {}),
        "artifacts": None,
        "contracts": {},
        "steps": steps,
        "history": [{"at": stamp, "event": "created"}],
    }


def load(path: Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ManifestError(f"manifest not found for run {Path(path).parent.name}")
    except json.JSONDecodeError as exc:
        raise ManifestError(f"manifest is not valid JSON (possibly truncated): {exc}")


def save(path: Path, manifest: dict) -> None:
    """Atomic replace so an interruption never leaves a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest["updated_at"] = now()
    leaks = find_sensitive(manifest)
    if leaks:
        raise ManifestError("refusing to persist manifest containing sensitive data at: " + ", ".join(leaks))
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, sort_keys=False)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    try:  # make the rename itself durable where the platform allows it
        dfd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


def step(manifest: dict, step_id: str) -> dict:
    for s in manifest["steps"]:
        if s["id"] == step_id:
            return s
    raise ManifestError(f"unknown step {step_id}")


def output_problem(key: str, value) -> Optional[str]:
    if key.endswith("wasm_hash") or key.endswith("sha256") or key.endswith("tx_hash"):
        return None if isinstance(value, str) and strkey.HEX64_RE.match(value) else f"{key} must be 64 lowercase hex"
    if key.endswith("contract_id"):
        return None if strkey.is_valid("contract", value) else f"{key} is not a valid contract strkey"
    if key.endswith("address"):
        return None if strkey.is_valid("account", value) else f"{key} is not a valid account strkey"
    if key.endswith("ledger"):
        return None if isinstance(value, int) and not isinstance(value, bool) and value > 0 else f"{key} must be a positive integer"
    return None


def writes_started(manifest: dict) -> bool:
    return any(s.get("network") == "write" and s.get("status") in STARTED_WRITE_STATES for s in manifest.get("steps", []))


def validate(
    manifest: dict,
    *,
    plan: Optional[dict] = None,
    plan_sha256: Optional[str] = None,
    cfg: Optional[NetworkConfig] = None,
    git_commit: Optional[str] = None,
    allow_commit_change: bool = False,
    repo_root: Optional[Path] = None,
    run_id: Optional[str] = None,
    strict: bool = False,
) -> List[str]:
    """`strict` is the profile for real runs (resume, preflight, publication):
    every succeeded/failed_onchain write must carry a verifiable confirmation
    record bound to its attempt, and contracts must match their deploy steps,
    namespace and salts (Codex B Phase 2 §5, P0)."""
    problems: List[str] = []
    if manifest.get("schema_version") != SCHEMA:
        return [f"schema_version must be {SCHEMA}"]
    if run_id is not None and manifest.get("run_id") != run_id:
        problems.append("manifest run_id does not match its run directory")
    if plan_sha256 is not None and manifest.get("plan", {}).get("sha256") != plan_sha256:
        problems.append("deploy plan changed since this run started (sha256 mismatch); start a new run")
    if cfg is not None and manifest.get("network") != network_fingerprint(cfg):
        problems.append("network fingerprint differs from current configuration (passphrase or RPC host changed)")
    if git_commit and manifest.get("git", {}).get("commit") != git_commit:
        if not allow_commit_change:
            problems.append("git commit differs from the commit that started this run")
        elif writes_started(manifest):
            problems.append("git commit changed after network writes started; start a new run (commit change refused)")
    deployer = (manifest.get("deployer") or {}).get("address")
    if deployer is not None and not strkey.is_valid("account", deployer):
        problems.append("deployer.address is not a valid account strkey")

    steps = manifest.get("steps", [])
    ids = [s.get("id") for s in steps]
    if len(ids) != len(set(ids)):
        problems.append("duplicate step ids")
    plan_steps = {p["id"]: p for p in (plan or {}).get("steps", [])}
    if plan is not None and ids != [s["id"] for s in plan.get("steps", [])]:
        problems.append("step list does not match the deploy plan")
    seen: Dict[str, dict] = {}
    for s in steps:
        status = s.get("status")
        if status not in STATES:
            problems.append(f"{s.get('id')}: invalid status {status!r}")
        spec = plan_steps.get(s.get("id"))
        if spec is not None:
            if s.get("kind") != spec.get("kind") or s.get("network") != spec.get("network", "none"):
                problems.append(f"{s['id']}: kind/network differ from the deploy plan")
            if list(s.get("depends_on", [])) != list(spec.get("depends_on", [])):
                problems.append(f"{s['id']}: dependencies differ from the deploy plan")
        for dep in s.get("depends_on", []):
            if dep not in seen:
                problems.append(f"{s['id']}: dependency {dep} is unknown or declared later")
            elif status in ("running", "succeeded", "unknown", "failed_onchain") and seen[dep].get("status") != "succeeded":
                problems.append(f"{s['id']}: is {status} but dependency {dep} is {seen[dep].get('status')}")
        if status == "succeeded" and not s.get("finished_at"):
            problems.append(f"{s['id']}: succeeded without finished_at")
        if status in ("unknown", "failed_onchain") and s.get("network") == "write":
            if not s.get("attempts_log"):
                problems.append(f"{s['id']}: {status} without an attempt record")
        for a in s.get("attempts_log") or []:
            sub = a.get("submission")
            if sub is not None and (s.get("network") != "write" or sub not in ("not_started", "started")):
                problems.append(f"{s.get('id')}: attempt {a.get('attempt')} has an invalid submission marker {sub!r}")
            elif sub == "not_started" and a.get("tx_hash"):
                problems.append(f"{s.get('id')}: attempt {a.get('attempt')} has a printed hash but submission=not_started")
        if status == "failed_onchain":
            outs = s.get("outputs") or {}
            if not (outs.get("tx_hash") and outs.get("ledger")):
                problems.append(f"{s['id']}: failed_onchain requires tx_hash and ledger")
        for key, value in (s.get("outputs") or {}).items():
            issue = output_problem(key, value)
            if issue:
                problems.append(f"{s['id']}: {issue}")
        if spec is not None and status == "succeeded":
            for key in spec.get("required_outputs", []):
                if key not in (s.get("outputs") or {}):
                    problems.append(f"{s['id']}: succeeded but required output {key} missing")
        seen[s.get("id")] = s

    for ack in manifest.get("acknowledged_unknown") or []:
        if ack.get("run_id") == manifest.get("run_id"):
            problems.append("acknowledged_unknown names this run itself")
        if ack.get("binding") is not None:
            atts = ack.get("attempts") or []
            if not atts or [a.get("step") for a in atts] != list(ack.get("steps") or []):
                problems.append(f"acknowledged_unknown {ack.get('run_id')}: steps do not match the bound attempts")
    registry = manifest.get("artifacts")
    if registry and repo_root is not None:
        problems += verify_artifacts(registry, repo_root)
    contracts = manifest.get("contracts", {})
    plan_roles = set((plan or {}).get("contracts", {}) or {})
    if plan is not None and plan_roles:
        extra = sorted(set(contracts) - plan_roles)
        if extra:
            problems.append("contracts recorded for roles not in the plan: " + ", ".join(extra))
    cids = [c.get("contract_id") for c in contracts.values() if c.get("contract_id")]
    if len(cids) != len(set(cids)):
        problems.append("two roles share the same contract id")
    for role, c in contracts.items():
        if c.get("contract_id") and not strkey.is_valid("contract", c["contract_id"]):
            problems.append(f"contracts.{role}: invalid contract id")
        if registry and c.get("wasm_hash"):
            art = registry.get("artifacts", {}).get(role)
            if art and art.get("sha256") != c["wasm_hash"]:
                problems.append(f"contracts.{role}: on-chain wasm hash differs from registered artifact")
        if c.get("expected_contract_id") and c.get("contract_id") and c["expected_contract_id"] != c["contract_id"]:
            problems.append(f"contracts.{role}: deployed id differs from precomputed id")
    if strict:
        problems += strict_problems(manifest, plan)
    leaks = find_sensitive(manifest)
    if leaks:
        problems.append("sensitive data present at: " + ", ".join(leaks))
    return problems


def bound_confirmations(manifest: dict) -> Dict[str, tuple]:
    """response_sha256 / tx hash -> (step, attempt) for every bound record."""
    out: Dict[str, tuple] = {}
    for s in manifest.get("steps", []):
        for a in s.get("attempts_log") or []:
            rec = (a.get("confirmation") or {}).get("record") or {}
            if rec.get("response_sha256"):
                out.setdefault("resp:" + rec["response_sha256"], (s["id"], a.get("attempt")))
            tx = ((rec.get("request") or {}).get("params") or {}).get("hash")
            if tx:
                out.setdefault("tx:" + tx, (s["id"], a.get("attempt")))
    return out


def strict_problems(manifest: dict, plan: Optional[dict]) -> List[str]:
    from . import collector

    p: List[str] = []
    net = manifest.get("network") or {}
    seen: Dict[str, tuple] = {}
    for s in manifest.get("steps", []):
        for a in s.get("attempts_log") or []:
            rec = (a.get("confirmation") or {}).get("record") or {}
            keys = []
            if rec.get("response_sha256"):
                keys.append("resp:" + rec["response_sha256"])
            tx = ((rec.get("request") or {}).get("params") or {}).get("hash")
            if tx:
                keys.append("tx:" + tx)
            for k in keys:
                owner = (s["id"], a.get("attempt"))
                if k in seen and seen[k] != owner:
                    p.append(f"{s['id']}: {k.split(':')[0]} already bound to {seen[k][0]} attempt {seen[k][1]} (reused proof)")
                seen.setdefault(k, owner)
        if s.get("network") != "write" or s.get("status") not in ("succeeded", "failed_onchain"):
            continue
        log = s.get("attempts_log") or []
        if not log:
            p.append(f"{s['id']}: {s['status']} without an attempt")
            continue
        att = log[-1]
        conf = att.get("confirmation") or {}
        want = "SUCCESS" if s["status"] == "succeeded" else "FAILED"
        tx = att.get("tx_hash")
        outs = s.get("outputs") or {}
        if not tx or outs.get("tx_hash") != tx:
            p.append(f"{s['id']}: output tx_hash is not the hash printed for attempt {att.get('attempt')}")
        if outs.get("ledger") is None or outs.get("ledger") != conf.get("ledger"):
            p.append(f"{s['id']}: output ledger differs from the confirmed inclusion ledger")
        if conf.get("status") != want:
            p.append(f"{s['id']}: confirmation status {conf.get('status')!r}, expected {want}")
        rec = conf.get("record")
        if conf.get("record_sha256") is None or conf.get("record_sha256") != (rec or {}).get("record_sha256"):
            p.append(f"{s['id']}: confirmation record digest not cited")
        p += [f"{s['id']}: {x}" for x in collector.verify_record(
            rec, run_id=manifest.get("run_id"), step=s["id"], attempt=att.get("attempt"), network=net,
            tx_hash=tx, status=want, ledger=conf.get("ledger"))]
    if plan is not None:
        by_role = {spec.get("constructs"): spec["id"] for spec in plan.get("steps", []) if spec.get("constructs")}
        scheme = plan.get("salt_scheme")
        ns = manifest.get("salt_namespace")
        for role, c in (manifest.get("contracts") or {}).items():
            if c.get("contract_id"):
                sid = by_role.get(role)
                st = next((x for x in manifest.get("steps", []) if x["id"] == sid), None) if sid else None
                if st is None or st.get("status") != "succeeded" or (st.get("outputs") or {}).get("contract_id") != c["contract_id"]:
                    p.append(f"contracts.{role}: contract id not produced by a confirmed deploy step")
                if c.get("expected_contract_id") != c["contract_id"]:
                    p.append(f"contracts.{role}: deployed id is not the precomputed id")
            if scheme and c.get("expected_contract_id"):
                comp = ((plan.get("contracts") or {}).get(role) or {}).get("salt_component")
                label = str(scheme.get("label", "")).replace("{namespace}", str(ns)).replace("{component}", str(comp))
                if c.get("salt_label") != label or c.get("salt") != sha256_text(label):
                    p.append(f"contracts.{role}: salt/label differ from the run namespace {ns!r}")
    return p


def require_valid(manifest: dict, **kwargs) -> None:
    problems = validate(manifest, **kwargs)
    if problems:
        raise ManifestError("manifest inconsistent:\n  - " + "\n  - ".join(problems))


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@contextlib.contextmanager
def run_lock(directory: Path, name: str = ".lock") -> Iterator[None]:
    """Exclusive lock file; stale locks (dead pid) are taken over."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / name
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            break
        except FileExistsError:
            try:
                pid = int(lock.read_text().strip() or "0")
            except (OSError, ValueError):
                pid = 0
            if pid and _pid_alive(pid):
                raise ManifestError(f"{'run' if name == '.lock' else 'state directory'} is locked by running process {pid}")
            lock.unlink(missing_ok=True)
    else:
        raise ManifestError("could not acquire lock")
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)
