"""Data-driven, resumable deployment pipeline.

The plan (infra/testnet/deploy-plan.json) lists steps. Each step is one of:
  builtin  offline Python function (register/verify artifacts, check contract
           interfaces, derive ids, record contracts, compare fetched bytes)
  stellar  one Stellar CLI call through StellarCli (isolated)
and declares `network`: none | read | write. The declaration is verified
against the effect derived from the argv (stellar_cli.classify): a step that
declares `read` can never submit a transaction (P0-02).

Nothing contract-specific is invented here: constructor arguments and
invocations are plan data and stay `blocked_by` until the ABI is confirmed
(Claude A, TASK-004). A step whose command is incomplete, or that still
carries a PENDING marker, can only exist as a blocked step.

Network-writing steps run only when ALL of these hold, re-checked before
EVERY write, including on resume (WriteGuard):
  1. plan.network_writes_allowed is true (reviewed, committed change);
  2. --execute was passed;
  3. MT7_ALLOW_NETWORK_WRITES=testnet in the process environment;
  4. the network config is Testnet and its RPC host is in the reviewed list;
  5. the git tree is clean and still at the commit that started the run;
  6. the plan is complete (no blocked step, no pending marker);
  7. the deployer identity was confirmed against the predicted address;
  8. the artifacts still hash to the registry and the manifest is consistent;
  9. the run is not abandoned, and every uncertain write attempt of another
     run on this network is acknowledged by THIS run for that exact attempt
     (I-04: run, step, attempt, start, hash), or no such attempt exists.
Phase 1 ships with (1) false and the plan blocked.

I-04 recovery policy (docs/TASK-007-I04-RECOVERY.md): an interruption before
the durable submission marker is provably harmless and the write is repeated;
after it, the attempt is uncertain until a terminal getTransaction answer is
reconciled. Acknowledging or abandoning resolves, re-sends and undoes nothing.
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set

from . import manifest as mf
from . import strkey
from .artifacts import register as register_artifacts
from .artifacts import sha256_file
from .artifacts import verify as verify_artifacts
from .config import NetworkConfig, TESTNET_PASSPHRASE, ensure_private_dir
from . import collector
from .errors import (
    ArtifactError,
    Blocked,
    CommandFailed,
    ConfigError,
    EvidenceError,
    ManifestError,
    NetworkWriteRefused,
    ReconcileRequired,
    TransactionFailed,
)
from .proc import tail
from .sanitize import sanitize_text
from .stellar_cli import StellarCli, classify, completeness_problems

PLAN_SCHEMA = "mandate.testnet.deploy-plan/v1"
PLACEHOLDER_RE = re.compile(r"\{([a-z_]+)(?::([A-Za-z0-9_.\-]+))?\}")
NETWORK_MODES = ("none", "read", "write")
EFFECT_TO_MODE = {"local": "none", "read": "read", "write": "write"}
CAPTURE_TYPES = {"hex64", "contract_id", "account_id", "text", "stdout_file", "json"}
NAMESPACE_RE = re.compile(r"^v[0-9]+(-[a-z0-9]+)*$")
PARAM_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,40}$")
PARAM_VALUE_RE = re.compile(r"^[0-9]{1,10}$")
STAGES = ("build", "verify_artifacts", "predict", "identity", "upload", "deploy", "verify_deployment", "bootstrap", "check")
TX_HASH_RE = re.compile(r"[Tt]ransaction hash(?: is)?:?\s*([0-9a-f]{64})\b")
RECONCILE_OUTCOMES = ("succeeded", "failed_onchain", "not_submitted")
# `never_signed` was removed (Codex B Phase 2 §5): the absence of a printed
# hash does not prove that nothing was signed or submitted.
NOT_SUBMITTED_BASES = ("tx_expired_not_found",)
ABI_DECIDED = "decided"
# I-04 recovery (Codex B R3 §3 / post-commit §4): an acknowledgement covers
# ONE attempt, identified by run, step, attempt number, start time and the
# printed hash (null when none was printed). Entries without this binding
# (written before it existed) cover nothing.
ACK_BINDING = "attempt/v1"
ACK_NOTE = "abandoning a run does not undo its possible effects"
ACK_TOKEN_RE = re.compile(r"^(?P<run>[A-Za-z0-9][A-Za-z0-9_.\-]{0,63})"
                          r"(?:/(?P<step>[a-z0-9_.\-]+)#(?P<attempt>[1-9][0-9]{0,5})(?:@(?P<hash>[0-9a-f]{64}|none))?)?$")
ABANDON_NOTE = "abandoned: never writes again; possible effects of its writes are not undone"
# Write attempt `submission` marker, persisted durably before it changes:
#   not_started  attempt recorded, no process that can sign or submit spawned
#   started      recorded immediately BEFORE the Stellar CLI is spawned
# Only `not_started` proves non-submission. A write attempt without the marker
# (older manifest) is treated as `started`.
SUBMISSION_STATES = ("not_started", "started")


# plan validation -------------------------------------------------------------

def load_plan(path: Path) -> tuple:
    raw = Path(path).read_text(encoding="utf-8")
    try:
        plan = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"deploy plan is not valid JSON: {exc}")
    validate_plan(plan)
    return plan, mf.sha256_text(raw)


def _strings(obj) -> List[str]:
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, list):
        return [s for x in obj for s in _strings(x)]
    if isinstance(obj, dict):
        return [s for v in obj.values() for s in _strings(v)]
    return []


def _placeholders(step: dict) -> List[tuple]:
    found = []
    for key in ("stellar_args", "params", "expect", "expect_json", "capture"):
        for text in _strings(step.get(key)):
            found += [(m.group(1), m.group(2)) for m in PLACEHOLDER_RE.finditer(text)]
    return found


def _has_pending_marker(step: dict) -> bool:
    return any("PENDING" in s for s in _strings({k: v for k, v in step.items() if k not in ("blocked_by", "description")}))


def plan_problems(plan: dict) -> List[str]:
    problems: List[str] = []
    if plan.get("schema_version") != PLAN_SCHEMA:
        problems.append(f"schema_version must be {PLAN_SCHEMA}")
    if not isinstance(plan.get("network_writes_allowed"), bool):
        problems.append("network_writes_allowed must be a boolean")
    contracts = plan.get("contracts", {})
    if not isinstance(contracts, dict):
        problems.append("contracts must be an object")
        contracts = {}
    scheme = plan.get("salt_scheme")
    if scheme is not None:
        if not isinstance(scheme, dict) or "{namespace}" not in str(scheme.get("label")) or "{component}" not in str(scheme.get("label")):
            problems.append("salt_scheme.label must contain {namespace} and {component}")
        comps = [c.get("salt_component") for c in contracts.values()]
        if None in comps or len(set(comps)) != len(comps):
            problems.append("every contract needs a distinct salt_component under a salt_scheme")
    by_id: Dict[str, dict] = {}
    closure: Dict[str, Set[str]] = {}
    for s in plan.get("steps", []):
        sid = s.get("id")
        if not sid or not re.match(r"^[a-z0-9_.\-]+$", str(sid)):
            problems.append(f"invalid step id {sid!r}")
            continue
        if sid in by_id:
            problems.append(f"duplicate step id {sid}")
        deps: Set[str] = set()
        for dep in s.get("depends_on", []):
            if dep not in by_id:
                problems.append(f"{sid}: depends_on {dep} must reference an earlier step")
            else:
                deps |= {dep} | closure[dep]
        by_id[sid] = s
        closure[sid] = deps
        blocked = bool(s.get("blocked_by"))
        if s.get("kind") not in ("builtin", "stellar"):
            problems.append(f"{sid}: kind must be builtin or stellar")
        mode = s.get("network", "none")
        if mode not in NETWORK_MODES:
            problems.append(f"{sid}: network must be one of {NETWORK_MODES}")
        if s.get("stage") is not None and s.get("stage") not in STAGES:
            problems.append(f"{sid}: stage must be one of {STAGES}")
        if s.get("kind") == "builtin":
            if s.get("builtin") not in BUILTINS:
                problems.append(f"{sid}: unknown builtin {s.get('builtin')!r}")
            if mode != "none":
                problems.append(f"{sid}: builtins are offline and must declare network=none")
        if s.get("kind") == "stellar":
            args = s.get("stellar_args")
            if args is None:
                if not blocked:
                    problems.append(f"{sid}: stellar_args missing; only a blocked step may omit its command")
            elif not isinstance(args, list) or not args:
                problems.append(f"{sid}: stellar_args must be a non-empty list")
            else:
                try:
                    derived = EFFECT_TO_MODE[classify(args)]
                except ConfigError as exc:
                    problems.append(f"{sid}: {exc}")
                    derived = None
                if derived is not None and derived != mode:
                    problems.append(f"{sid}: declared network={mode} but the command's verified effect is {derived}")
                if completeness_problems(args) and not blocked:
                    problems.append(f"{sid}: incomplete command ({'; '.join(completeness_problems(args))}); must be blocked")
        role = s.get("constructs")
        if role is not None:
            c = contracts.get(role)
            if c is None:
                problems.append(f"{sid}: constructs unknown contract role {role!r}")
            elif (c.get("constructor") or {}).get("abi_status") != ABI_DECIDED and not blocked:
                problems.append(f"{sid}: constructor ABI of {role} is not decided; step must be blocked")
        if _has_pending_marker(s) and not blocked:
            problems.append(f"{sid}: carries a PENDING marker but is not blocked")
        for name, arg in _placeholders(s):
            if name == "out":
                ref = (arg or "").rpartition(".")[0]
                if ref not in deps:
                    problems.append(f"{sid}: uses output of {ref!r} without depending on it (directly or transitively)")
            elif name == "artifact":
                if not any(by_id[d].get("builtin") == "register_artifacts" for d in deps):
                    problems.append(f"{sid}: uses an artifact without depending on register_artifacts")
        cap = s.get("capture")
        if cap and cap.get("type") not in CAPTURE_TYPES:
            problems.append(f"{sid}: capture.type must be one of {sorted(CAPTURE_TYPES)}")
        if cap and cap.get("type") == "stdout_file" and "{run_dir}" not in str(cap.get("path", "")):
            problems.append(f"{sid}: stdout_file capture must write inside {{run_dir}}")
    return problems


def validate_plan(plan: dict) -> None:
    problems = plan_problems(plan)
    if problems:
        raise ConfigError("invalid deploy plan:\n  - " + "\n  - ".join(problems))


def plan_status(plan: dict) -> dict:
    """Completeness of a structurally valid plan (what still blocks deployment)."""
    blocked = [s["id"] for s in plan.get("steps", []) if s.get("blocked_by")]
    incomplete = [
        s["id"] for s in plan.get("steps", [])
        if s.get("kind") == "stellar" and (s.get("stellar_args") is None or completeness_problems(s.get("stellar_args") or []))
    ]
    pending = [s["id"] for s in plan.get("steps", []) if _has_pending_marker(s)]
    contracts = plan.get("contracts", {}) or {}
    blocked_contracts = sorted(r for r, c in contracts.items() if c.get("blocked_by") or not c.get("artifact") or not c.get("package"))
    undecided_abi = sorted(r for r, c in contracts.items() if (c.get("constructor") or {}).get("abi_status") != ABI_DECIDED)
    blockers = sorted({b for s in plan.get("steps", []) for b in s.get("blocked_by", [])}
                      | {b for c in contracts.values() for b in c.get("blocked_by", [])})
    return {
        "complete": not (blocked or incomplete or pending or blocked_contracts or undecided_abi),
        "blocked_steps": blocked,
        "incomplete_steps": incomplete,
        "pending_marker_steps": pending,
        "blocked_contracts": blocked_contracts,
        "undecided_constructor_abi": undecided_abi,
        "blockers": blockers,
        "network_writes_allowed": bool(plan.get("network_writes_allowed")),
    }


# write guard -----------------------------------------------------------------

@dataclass
class WriteGuard:
    plan: dict
    execute_flag: bool
    cfg: NetworkConfig
    git: dict
    manifest: dict = field(default_factory=dict)

    def reasons(self) -> List[str]:
        reasons = []
        if not self.plan.get("network_writes_allowed"):
            reasons.append("deploy plan has network_writes_allowed=false (phase lock)")
        if not self.execute_flag:
            reasons.append("--execute not given")
        if not self.cfg.allow_network_writes:
            reasons.append("MT7_ALLOW_NETWORK_WRITES is not 'testnet' in the process environment")
        if self.cfg.passphrase != TESTNET_PASSPHRASE or self.cfg.name != "testnet":
            reasons.append("network is not Testnet")
        if not self.cfg.rpc_reviewed:
            reasons.append("RPC host is not in the committed (reviewed) allow-list")
        if self.git.get("dirty") is not False:
            reasons.append("git working tree is not clean (D-09)")
        started = (self.manifest.get("git") or {}).get("commit")
        if started and self.git.get("commit") != started:
            reasons.append("git commit differs from the commit that started this run")
        status = plan_status(self.plan)
        if not status["complete"]:
            reasons.append("deploy plan is incomplete (blocked or pending steps remain)")
        if not (self.manifest.get("deployer") or {}).get("confirmed_at"):
            reasons.append("deployer identity not confirmed against the predicted address")
        return reasons

    def check(self, step_id: str) -> None:
        reasons = self.reasons()
        if reasons:
            raise NetworkWriteRefused(f"network write refused for step {step_id}: " + "; ".join(reasons))


# placeholder resolution ------------------------------------------------------

def salt_label(plan: dict, role: str, namespace: str) -> str:
    scheme = plan["salt_scheme"]
    component = (plan.get("contracts", {}).get(role) or {}).get("salt_component")
    if not component:
        raise ConfigError(f"contract {role} has no salt_component")
    return scheme["label"].replace("{namespace}", namespace).replace("{component}", component)


def resolve_namespace(plan: Optional[dict], explicit: Optional[str] = None, recorded: Optional[str] = None,
                      *, existing_run: bool = False) -> Optional[str]:
    """THE single rule for the effective salt namespace (N-01, Codex B R1 final).

    Used by `deploy predict`, run creation, id derivation and resume, so the
    four contract ids predicted and persisted for the same parameters are
    always equal:

      * existing run: the namespace recorded in its manifest, always (historical
        manifests, even `v1`, keep theirs). An explicit value that differs is
        refused, never silently replaced;
      * new run: the explicit value, else the plan's `salt_scheme.default_namespace`.
        There is no hidden fallback: a scheme without default needs an explicit
        value. Namespaces in `salt_scheme.reserved_namespaces` (the package's
        reference instances) are refused for new runs;
      * plans without a salt scheme (unit tests) use run-scoped salts: None.
    """
    if explicit is not None and not NAMESPACE_RE.match(explicit):
        raise ConfigError("--salt-namespace must look like v2, v2-scn-c, v2-scn-c-r2 ...")
    scheme = (plan or {}).get("salt_scheme")
    if existing_run:
        if explicit is not None and explicit != recorded:
            raise ManifestError(f"salt namespace differs from the one that started this run "
                                f"({explicit!r} != recorded {recorded!r}); start a new run")
        if scheme and (not recorded or not NAMESPACE_RE.match(str(recorded))):
            raise ManifestError("run manifest has no valid salt namespace")
        return recorded
    if not scheme:
        return explicit
    ns = explicit if explicit is not None else scheme.get("default_namespace")
    if not ns or not NAMESPACE_RE.match(str(ns)):
        raise ConfigError("salt scheme has no valid default_namespace: pass --salt-namespace explicitly")
    if ns in (scheme.get("reserved_namespaces") or []):
        raise ConfigError(f"salt namespace {ns!r} is reserved (reference instances of the contract package); "
                          f"use the plan default {scheme.get('default_namespace')!r} or a derived one")
    return ns


def namespace_runs(state_dir: Path, namespace: str, passphrase_sha256: Optional[str]) -> List[str]:
    """Run ids in this state dir that already use `namespace` on the same network.
    Same deployer + network + namespace = the same contract ids, so a scenario or
    a repetition needs its own namespace (v2-scn-c, v2-scn-c-r2)."""
    out = []
    runs = Path(state_dir) / "runs"
    for path in sorted(runs.glob("*/manifest.json")) if runs.is_dir() else []:
        try:
            m = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ManifestError(f"unreadable manifest {path.parent.name}: cannot prove namespace {namespace!r} is free")
        net = (m.get("network") or {}).get("passphrase_sha256")
        if m.get("salt_namespace") == namespace and (passphrase_sha256 is None or net in (None, passphrase_sha256)):
            out.append(path.parent.name)
    return out


def run_active(run_dir: Path) -> Optional[int]:
    """pid of a LIVE process holding the run lock (manifest.run_lock), else
    None. A missing, unreadable or dead-pid lock is not activity: run_lock
    itself would take it over."""
    try:
        pid = int((Path(run_dir) / ".lock").read_text().strip() or "0")
    except (OSError, ValueError):
        return None
    return pid if pid > 0 and mf._pid_alive(pid) else None


def submission_not_started(step_state: dict) -> bool:
    """True only when the last attempt of a WRITE step durably recorded that no
    process able to sign or submit was spawned (submission=not_started)."""
    log = step_state.get("attempts_log") or []
    return bool(log) and log[-1].get("submission") == "not_started"


def attempt_identity(run_id: str, step_state: dict) -> dict:
    """The uncertain attempt of a step: always its LAST attempt (the one that
    reconcile resolves and that resume relabels). `attempt` is None for a
    `running` step without any attempt record (hand-edited or legacy state):
    still uncertain, and never equal to a real attempt."""
    log = step_state.get("attempts_log") or []
    last = log[-1] if log else {}
    return {"run_id": run_id, "step": step_state.get("id"), "attempt": last.get("attempt"),
            "started_at": last.get("started_at"), "tx_hash": last.get("tx_hash")}


def identity_key(ident: dict) -> tuple:
    return (ident.get("run_id"), ident.get("step"), ident.get("attempt"), ident.get("started_at"), ident.get("tx_hash"))


def ack_token(ident: dict) -> str:
    """Operator token naming exactly one attempt: RUN/STEP#N@HASH (or @none).
    A `running` step without any attempt record has no attempt to name: only
    the run-wide form (RUN_ID) can acknowledge it."""
    if ident.get("attempt") is None:
        return ident["run_id"]
    return f"{ident['run_id']}/{ident['step']}#{ident['attempt']}@{ident.get('tx_hash') or 'none'}"


def _token_names(token: tuple, ident: dict) -> bool:
    """An exact token (raw, run, step, attempt, hash|None) names this attempt:
    same run, step and attempt number, and the same printed hash when given."""
    _, run, step, attempt, tx = token
    return (run == ident.get("run_id") and step == ident.get("step") and attempt == ident.get("attempt")
            and (tx is None or tx == (ident.get("tx_hash") or "none")))


def uncertain_runs(state_dir: Path, passphrase_sha256: Optional[str]) -> Dict[str, dict]:
    """Runs on this network whose writes have an UNCERTAIN outcome (I-04).

    * `unknown`: status unknown (no terminal response bound to the hash);
    * `interrupted`: a WRITE step left `running` by a run that holds no live
      lock (orphaned: the process died mid-write) whose attempt may have been
      submitted. It is exactly as uncertain as `unknown`, even though only
      resuming that run would relabel it;
    * `in_progress`: a write step `running` in a run whose lock is held by a
      live process (`active_pid`): not unknown, not acknowledgeable; wait.

    A dead run's write left `running` with submission=not_started is NOT
    uncertain: nothing able to sign was spawned (resume repeats it).
    `attempts` gives, per uncertain step, the identity of the attempt
    (attempt_identity) that an acknowledgement must name; `abandoned` tells
    whether the run was abandoned (which resolves nothing).

    Such a write may still be (or already be) included: abandoning its run
    undoes nothing."""
    out: Dict[str, dict] = {}
    runs = Path(state_dir) / "runs"
    for path in sorted(runs.glob("*/manifest.json")) if runs.is_dir() else []:
        try:
            m = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ManifestError(f"unreadable manifest {path.parent.name}: cannot rule out writes of unknown outcome")
        net = (m.get("network") or {}).get("passphrase_sha256")
        if passphrase_sha256 is not None and net not in (None, passphrase_sha256):
            continue
        steps = m.get("steps", [])
        unknown = [s for s in steps if s.get("status") == "unknown"]
        running = [s for s in steps if s.get("status") == "running" and s.get("network") == "write"]
        if not (unknown or running):
            continue
        pid = run_active(path.parent) if running else None
        interrupted = [] if pid else [s for s in running if not submission_not_started(s)]
        if not (unknown or interrupted or pid):
            continue  # only dead writes that provably never started submitting
        run_id = path.parent.name
        out[run_id] = {"unknown": [s["id"] for s in unknown], "interrupted": [s["id"] for s in interrupted],
                       "in_progress": [s["id"] for s in running] if pid else [], "active_pid": pid,
                       "abandoned": bool(m.get("abandoned")),
                       "attempts": {s["id"]: attempt_identity(run_id, s) for s in unknown + interrupted}}
    return out


def unknown_runs(state_dir: Path, passphrase_sha256: Optional[str]) -> Dict[str, List[str]]:
    """{run_id: uncertain write steps} (unknown + orphaned running), see uncertain_runs."""
    return {r: v["unknown"] + v["interrupted"] for r, v in uncertain_runs(state_dir, passphrase_sha256).items()
            if v["unknown"] or v["interrupted"]}


def salt_for(plan: Optional[dict], role: str, run_id: str, namespace: Optional[str]) -> str:
    """TASK-004 scheme (plan.salt_scheme): SHA-256 over the UTF-8 label
    "mandate:testnet:<namespace>:<component>". Plans without a scheme (tests)
    keep the run-scoped SHA-256("mt7|<run_id>|<role>")."""
    if plan and plan.get("salt_scheme"):
        if not namespace or not NAMESPACE_RE.match(namespace):
            raise ConfigError("salt namespace must look like v1, v2, v1-c ...")
        return mf.sha256_text(salt_label(plan, role, namespace))
    return mf.sha256_text(f"mt7|{run_id}|{role}")


def _norm_json(value):
    """i128/u64 may be printed as strings by the CLI: compare numerically."""
    if isinstance(value, str) and re.match(r"^-?[0-9]+$", value):
        return int(value)
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, dict):
        return {k: _norm_json(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_norm_json(v) for v in value]
    return value


class Context:
    """Placeholder resolution against config, manifest and identities."""

    def __init__(self, cfg: NetworkConfig, manifest: dict, run_dir: Path, identities: Dict[str, str],
                 plan: Optional[dict] = None):
        self.cfg = cfg
        self.manifest = manifest
        self.run_dir = run_dir
        self.identities = identities
        self.plan = plan

    def value(self, name: str, arg: Optional[str]) -> str:
        if name == "repo" and arg is None:
            return str(self.cfg.repo_root)
        if name == "run_dir" and arg is None:
            return str(self.run_dir)
        if name == "deployer" and arg is None:
            address = (self.manifest.get("deployer") or {}).get("address")
            if not address:
                raise ConfigError("deployer public address not set for this run (mt7 deploy run --deployer-address G...)")
            return address
        if name == "salt" and arg:
            # Deterministic: resuming a run reuses the same salt (same id).
            return salt_for(self.plan, arg, self.manifest["run_id"], self.manifest.get("salt_namespace"))
        if name == "param" and arg:
            params = self.manifest.get("parameters") or {}
            if arg not in params:
                raise ConfigError(f"run parameter {arg!r} not set (mt7 deploy run --param {arg}=...)")
            return str(params[arg])
        if name == "identity":
            if arg not in self.identities:
                raise ConfigError(f"unknown identity role {arg!r}")
            return self.identities[arg]
        if name == "out":
            step_id, _, key = (arg or "").rpartition(".")
            outputs = mf.step(self.manifest, step_id).get("outputs", {})
            if key not in outputs:
                raise ManifestError(f"output {arg} not available (step not completed?)")
            return str(outputs[key])
        if name == "artifact":
            role, _, key = (arg or "").rpartition(".")
            registry = (self.manifest.get("artifacts") or {}).get("artifacts", {})
            if role not in registry or key not in ("path", "sha256"):
                raise ManifestError(f"artifact {arg} not registered")
            entry = registry[role]
            return str(self.cfg.repo_root / entry["path"]) if key == "path" else entry["sha256"]
        raise ConfigError(f"unknown placeholder {{{name}{':' + arg if arg else ''}}}")

    def resolve(self, template):
        if isinstance(template, str):
            return PLACEHOLDER_RE.sub(lambda m: self.value(m.group(1), m.group(2)), template)
        if isinstance(template, list):
            return [self.resolve(t) for t in template]
        if isinstance(template, dict):
            return {k: self.resolve(v) for k, v in template.items()}
        return template


def _relativize(argv: List[str], cfg: NetworkConfig, run_dir: Path) -> List[str]:
    root = str(cfg.repo_root)
    out = []
    for a in argv:
        a = a.replace(str(run_dir), "<run_dir>").replace(str(cfg.private_dir), "<private>").replace(root, ".")
        out.append(sanitize_text(a)[0])
    return out


def capture(spec: dict, stdout: str, stderr: str, ctx: Optional[Context] = None) -> Dict[str, object]:
    if not spec:
        return {}
    if spec["type"] == "stdout_file":
        target = Path(ctx.resolve(spec["path"])) if ctx else None
        if target is None or not str(target.resolve()).startswith(str(ctx.run_dir.resolve())):
            raise ConfigError("stdout_file capture must stay inside the run directory")
        if not stdout.strip():
            raise CommandFailed("command succeeded but produced no output to capture", returncode=0)
        target.parent.mkdir(parents=True, exist_ok=True)
        clean = sanitize_text(stdout)[0]
        target.write_text(clean, encoding="utf-8")
        return {spec["as"]: mf.sha256_text(clean)}
    source = stdout if spec.get("from", "stdout") == "stdout" else stderr
    lines = [l.strip() for l in source.splitlines() if l.strip()]
    if not lines:
        raise CommandFailed("command succeeded but produced no output to capture", returncode=0)
    candidate = lines[-1]
    pattern = spec.get("regex")
    if pattern:
        m = None
        for line in reversed(lines):
            m = re.search(pattern, line)
            if m:
                break
        if not m:
            raise CommandFailed("expected output not found in command output", returncode=0)
        candidate = m.group(1)
    kind = spec["type"]
    if kind == "json":
        try:
            value = json.loads(lines[-1])
        except json.JSONDecodeError:
            raise CommandFailed("expected a JSON return value on the last output line", returncode=0)
        return {spec["as"]: json.dumps(value, sort_keys=True)}
    ok = {
        "hex64": lambda v: bool(strkey.HEX64_RE.match(v)),
        "contract_id": lambda v: strkey.is_valid("contract", v),
        "account_id": lambda v: strkey.is_valid("account", v),
        "text": lambda v: True,
    }[kind](candidate)
    if not ok:
        raise CommandFailed(f"captured value is not a valid {kind}", returncode=0)
    return {spec["as"]: candidate}


def json_matches(recorded: Optional[str], wanted) -> bool:
    if recorded is None:
        return False
    try:
        have = json.loads(recorded)
    except (TypeError, json.JSONDecodeError):
        return False
    return _norm_json(have) == _norm_json(wanted)


def tx_hash_in(*texts: str) -> Optional[str]:
    for text in texts:
        m = TX_HASH_RE.search(text or "")
        if m:
            return m.group(1)
    return None


# builtins -------------------------------------------------------------------

def b_register_artifacts(pipe: "Pipeline", step: dict, params: dict) -> dict:
    mapping = params.get("artifacts")
    if not mapping:  # single source of truth: plan.contracts[role].artifact
        contracts = pipe.plan.get("contracts", {})
        missing = sorted(r for r, c in contracts.items() if not c.get("artifact"))
        if missing:
            raise ArtifactError("artifact path not declared for: " + ", ".join(missing))
        mapping = {r: str(pipe.cfg.repo_root / c["artifact"]) for r, c in contracts.items()}
    paths = {role: Path(p) for role, p in mapping.items()}
    registry = register_artifacts(paths, pipe.cfg.repo_root, pipe.cfg.max_wasm_bytes)
    pipe.manifest["artifacts"] = registry
    (pipe.run_dir / "artifacts.json").write_text(json.dumps(registry, indent=2) + "\n", encoding="utf-8")
    return {f"{role}_sha256": e["sha256"] for role, e in registry["artifacts"].items()}


def b_verify_artifacts(pipe: "Pipeline", step: dict, params: dict) -> dict:
    registry = pipe.manifest.get("artifacts")
    if not registry:
        raise ArtifactError("no registered artifacts to verify")
    problems = verify_artifacts(registry, pipe.cfg.repo_root)
    if problems:
        raise ArtifactError("artifact verification failed:\n  - " + "\n  - ".join(problems))
    return {}


def b_check_expected_artifacts(pipe: "Pipeline", step: dict, params: dict) -> dict:
    """Registered bytes must be exactly the bytes published and tested by TASK-004."""
    registry = (pipe.manifest.get("artifacts") or {}).get("artifacts", {})
    problems = []
    for role, c in sorted(pipe.plan.get("contracts", {}).items()):
        want = c.get("expected") or {}
        got = registry.get(role)
        if not want.get("sha256"):
            problems.append(f"{role}: no expected sha256 in the plan")
        elif got is None:
            problems.append(f"{role}: not registered")
        else:
            if got["sha256"] != want["sha256"]:
                problems.append(f"{role}: sha256 {got['sha256'][:12]} differs from expected {want['sha256'][:12]}")
            if want.get("size_bytes") is not None and got.get("size_bytes") != want["size_bytes"]:
                problems.append(f"{role}: size {got.get('size_bytes')} differs from expected {want['size_bytes']}")
    if problems:
        raise ArtifactError("artifacts differ from the expected TASK-004 hashes:\n  - " + "\n  - ".join(problems))
    return {}


def b_compare_rebuild(pipe: "Pipeline", step: dict, params: dict) -> dict:
    """A local rebuild must reproduce the registered bytes (reproducibility)."""
    registry = (pipe.manifest.get("artifacts") or {}).get("artifacts", {})
    rebuilt = Path(params["rebuilt_dir"])
    problems = []
    for role, entry in sorted(registry.items()):
        path = rebuilt / Path(entry["path"]).name
        if not path.is_file():
            problems.append(f"{role}: {path.name} not produced by the rebuild")
        elif sha256_file(path) != entry["sha256"]:
            problems.append(f"{role}: rebuilt bytes differ from the registered artifact")
    if problems:
        raise ArtifactError("rebuild is not reproducible:\n  - " + "\n  - ".join(problems))
    return {}


def constructor_inputs(spec_text: str) -> Optional[List[str]]:
    """Input names of `__constructor` in `stellar contract info interface
    --output json` output (SCSpecEntry values, one JSON document or one per
    line). Returns None when the contract declares no constructor.
    The exact JSON shape must be confirmed against the first real artifact
    (A-01); the search is structural so it tolerates wrapping objects."""
    docs = []
    # The CLI may print informational lines ("ℹ️  Loading contract spec from
    # file...") before the JSON document; observed in the TASK-004 evidence.
    lines = spec_text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.lstrip().startswith(("[", "{"))), None)
    if start is None:
        raise ArtifactError("contract interface output is not JSON")
    body = "\n".join(lines[start:])
    try:
        docs.append(json.loads(body))
    except json.JSONDecodeError:
        for line in lines[start:]:
            if line.strip():
                try:
                    docs.append(json.loads(line))
                except json.JSONDecodeError:
                    raise ArtifactError("contract interface output is not JSON")

    def walk(node):
        if isinstance(node, dict):
            if node.get("name") == "__constructor" and isinstance(node.get("inputs"), list):
                return [str(i.get("name")) for i in node["inputs"] if isinstance(i, dict)]
            for v in node.values():
                found = walk(v)
                if found is not None:
                    return found
        elif isinstance(node, list):
            for v in node:
                found = walk(v)
                if found is not None:
                    return found
        return None

    for doc in docs:
        found = walk(doc)
        if found is not None:
            return found
    return None


def _reference_abi(pipe: "Pipeline", role: str) -> Optional[dict]:
    set_id = pipe.plan.get("artifact_set")
    if not set_id:
        return None
    from .artifact_set import reference_abi

    try:
        return reference_abi(pipe.cfg.repo_root / "infra" / "testnet", set_id, role)
    except (OSError, ArtifactError):
        raise ArtifactError(f"{role}: reference ABI of artifact set {set_id} missing")


def _abi_format(pipe: "Pipeline") -> int:
    set_id = pipe.plan.get("artifact_set")
    if not set_id:
        return 1
    from .artifact_set import abi_format_of

    return abi_format_of(pipe.cfg.repo_root / "infra" / "testnet", set_id)


def b_check_abi_offline(pipe: "Pipeline", step: dict, params: dict) -> dict:
    """Decode contractspecv0 from the REGISTERED bytes (no CLI) and require the
    full ABI (functions, inputs, types, outputs, UDTs, unions, errors, events)
    to equal the artifact set reference."""
    from . import wasm

    registry = (pipe.manifest.get("artifacts") or {}).get("artifacts", {})
    problems, out = [], {}
    for role, entry in sorted(registry.items()):
        ref = _reference_abi(pipe, role)
        try:
            info = wasm.inspect_contract((pipe.cfg.repo_root / entry["path"]).read_bytes())
        except (OSError, ArtifactError) as exc:
            problems.append(f"{role}: {exc}")
            continue
        diffs = wasm.abi_differences(ref or {}, wasm.normalize_abi(info["spec"], _abi_format(pipe)))
        if diffs:
            problems.append(f"{role}: " + "; ".join(diffs[:4]))
        out[f"{role}_protocol"] = str(info["env_meta"].get("protocol"))
    if problems:
        raise ArtifactError("embedded ABI differs from the reference:\n  - " + "\n  - ".join(problems))
    return out


def b_check_interfaces(pipe: "Pipeline", step: dict, params: dict) -> dict:
    from . import wasm

    problems = []
    for role, path in sorted(params.get("interfaces", {}).items()):
        ref = _reference_abi(pipe, role)
        if ref is not None:
            try:
                cli_abi = wasm.abi_from_cli_json(Path(path).read_text(encoding="utf-8"), _abi_format(pipe))
            except (OSError, ArtifactError) as exc:
                problems.append(f"{role}: {exc}")
                continue
            diffs = wasm.abi_differences(ref, cli_abi)
            if diffs:
                problems.append(f"{role}: CLI interface differs from the reference: " + "; ".join(diffs[:4]))
        decl = (pipe.plan.get("contracts", {}).get(role) or {}).get("constructor") or {}
        if decl.get("abi_status") != ABI_DECIDED:
            problems.append(f"{role}: constructor ABI not decided")
            continue
        try:
            found = constructor_inputs(Path(path).read_text(encoding="utf-8"))
        except OSError:
            problems.append(f"{role}: interface file missing")
            continue
        if found != list(decl.get("params") or []):
            problems.append(f"{role}: compiled __constructor inputs {found} differ from the plan {decl.get('params')}")
    if problems:
        raise ArtifactError("contract interface check failed:\n  - " + "\n  - ".join(problems))
    return {}


def b_derive_contract_ids(pipe: "Pipeline", step: dict, params: dict) -> dict:
    deployer = params["deployer_address"]
    out = {}
    for role, salt in sorted(params.get("salts", {}).items()):
        try:
            cid = strkey.contract_id_from_account(pipe.cfg.passphrase, deployer, salt)
        except ValueError as exc:
            raise ConfigError(str(exc))
        out[f"{role}_contract_id"] = cid
        entry = pipe.manifest.setdefault("contracts", {}).setdefault(role, {})
        entry["expected_contract_id"] = cid
        entry["salt"] = salt  # effective public salt, versioned with the run (scheme + namespace in the manifest)
        if pipe.plan.get("salt_scheme"):
            entry["salt_label"] = salt_label(pipe.plan, role, pipe.manifest.get("salt_namespace") or "")
    return out


def b_record_contract(pipe: "Pipeline", step: dict, params: dict) -> dict:
    role = params["role"]
    entry = pipe.manifest.setdefault("contracts", {}).setdefault(role, {})
    for key in ("contract_id", "wasm_hash"):
        if params.get(key):
            entry[key] = params[key]
    if not entry.get("expected_contract_id"):
        raise ManifestError(f"{role}: no precomputed contract id to compare with")
    problems = mf.validate({**pipe.manifest, "steps": []})
    if problems:
        raise ManifestError("contract record inconsistent:\n  - " + "\n  - ".join(problems))
    return {"contract_id": entry["contract_id"]}


def b_compare_fetched_wasm(pipe: "Pipeline", step: dict, params: dict) -> dict:
    fetched = Path(params["fetched_path"])
    if not fetched.is_file():
        raise ArtifactError("fetched wasm missing")
    actual = sha256_file(fetched)
    if actual != params["expected_sha256"]:
        raise ArtifactError("on-chain wasm differs from registered artifact")
    return {"fetched_sha256": actual}


def b_prove_executor_wiring(pipe: "Pipeline", step: dict, params: dict) -> dict:
    """The Executor exports no view, so its wiring is proven from facts already
    verified in this run instead of a fictitious call:
      1. its on-chain code is the registered artifact (compare_executor);
      2. that artifact's constructor is (gate: address) and it declares
         ExecError::WrongWiring = 902 (reference ABI);
      3. it was created with --gate = the recorded Gate (deploy command);
      4. Gate.config() names this Executor and the recorded Token.
    A constructor that succeeds under 2 can only exist if 4 held at creation;
    the Config is immutable, so 4 still holding confirms it."""
    problems = []
    ref = _reference_abi(pipe, "executor") or {}
    if ref.get("functions", {}).get("__constructor", {}).get("inputs") != [["gate", "address"]]:
        problems.append("reference Executor constructor is not (gate: address)")
    if ["WrongWiring", 902] not in ref.get("errors", {}).get("ExecError", []):
        problems.append("reference Executor does not declare ExecError::WrongWiring = 902")
    cmd = mf.step(pipe.manifest, "deploy_executor").get("command") or []
    if "--gate" not in cmd or cmd[cmd.index("--gate") + 1] != params["gate_id"]:
        problems.append("deploy_executor was not created with --gate = the recorded Gate")
    try:
        config = json.loads(params["gate_config"])
    except (TypeError, json.JSONDecodeError):
        config = {}
    if config.get("executor") != params["executor_id"] or config.get("token") != params["token_id"]:
        problems.append("Gate.config() does not name the recorded Executor and Token")
    if problems:
        raise ArtifactError("Executor wiring not proven:\n  - " + "\n  - ".join(problems))
    return {"proof": "code+constructor+creation+gate_config"}


def b_check_bootstrap_coherence(pipe: "Pipeline", step: dict, params: dict) -> dict:
    """Coherence of the confirmed initial state (Codex B Phase 2 §4, P1)."""
    problems = []

    def j(value):
        try:
            return _norm_json(json.loads(value)) if isinstance(value, str) else _norm_json(value)
        except json.JSONDecodeError:
            return None

    approve = mf.step(pipe.manifest, params["approve_step"])
    conf = (approve.get("attempts_log") or [{}])[-1].get("confirmation") or {}
    if approve.get("status") != "succeeded" or conf.get("status") != "SUCCESS":
        problems.append("the approve transaction is not confirmed SUCCESS (allowance validity unproven)")
    cmd = approve.get("command") or []
    live_until = int(params["live_until_ledger"])
    if "--live_until_ledger" not in cmd or cmd[cmd.index("--live_until_ledger") + 1] != str(live_until):
        problems.append("the confirmed approve did not carry live_until_ledger = the run parameter")
    expires = int(params["mandate_expires"])
    if live_until < expires:
        problems.append(f"allowance expires at {live_until}, before the mandates ({expires})")
    balance, supply, allowance = j(params["balance"]), j(params["supply"]), j(params["allowance"])
    if balance != supply:
        problems.append("single-holder demonstration: holder balance must equal the total supply")
    grants, states = [j(g) for g in params["grants"]], [j(x) for x in params["states"]]
    if any(not isinstance(g, dict) for g in grants) or any(not isinstance(x, dict) for x in states):
        problems.append("grant/state reads missing or malformed (absence is an inconsistency)")
    else:
        if sum(g["cap"] for g in grants) != allowance:
            problems.append("shared allowance must equal the sum of the mandate caps in this demonstration")
        if len({g["principal"] for g in grants}) != 1 or len({g["payee"] for g in grants}) != 1:
            problems.append("both mandates must share principal and payee")
        if len({g["agent"] for g in grants}) != len(grants):
            problems.append("each mandate must have its own agent")
        if any(g["expires"] != expires for g in grants):
            problems.append("a mandate expires differently from the run parameter")
        if any((x["spent"], x["seq"], x["revoked"]) != (0, 0, False) for x in states):
            problems.append("initial mandate states must be spent 0, seq 0, not revoked")
    if problems:
        raise ArtifactError("bootstrap incoherent:\n  - " + "\n  - ".join(problems))
    return {"coherent": "true"}


BUILTINS: Dict[str, Callable] = {
    "register_artifacts": b_register_artifacts,
    "verify_artifacts": b_verify_artifacts,
    "check_interfaces": b_check_interfaces,
    "check_abi_offline": b_check_abi_offline,
    "prove_executor_wiring": b_prove_executor_wiring,
    "check_bootstrap_coherence": b_check_bootstrap_coherence,
    "check_expected_artifacts": b_check_expected_artifacts,
    "compare_rebuild": b_compare_rebuild,
    "derive_contract_ids": b_derive_contract_ids,
    "record_contract": b_record_contract,
    "compare_fetched_wasm": b_compare_fetched_wasm,
}


def _no_confirmer(tx_hash: str) -> dict:
    raise RuntimeError("no terminal confirmer configured")


def binary_fingerprint(binary: str, path_env: Optional[str]) -> Optional[str]:
    found = shutil.which(binary, path=path_env)
    if not found:
        return None
    try:
        return sha256_file(Path(found).resolve())
    except OSError:
        return None


# pipeline ---------------------------------------------------------------------

class Pipeline:
    def __init__(
        self,
        plan: dict,
        plan_sha256: str,
        cfg: NetworkConfig,
        run_dir: Path,
        identities: Dict[str, str],
        git: dict,
        *,
        stellar_bin: str = "stellar",
        base_env=None,
        execute: bool = False,
        plan_path: str = "infra/testnet/deploy-plan.json",
        log: Callable[[str], None] = lambda msg: None,
        deployer: Optional[str] = None,
        state_dir: Optional[Path] = None,
        salt_namespace: Optional[str] = None,
        parameters: Optional[Dict[str, str]] = None,
        acknowledge_unknown: Optional[List[str]] = None,
        confirmer: Optional[Callable[[str], dict]] = None,
        git_refresh: Optional[Callable[[], dict]] = None,
        sleep: Callable[[float], None] = time.sleep,
        confirm_attempts: int = 20,
        confirm_interval_s: float = 3.0,
    ):
        self.plan = plan
        self.plan_sha256 = plan_sha256
        self.cfg = cfg
        self.run_dir = Path(run_dir)
        self.state_dir = Path(state_dir) if state_dir else self.run_dir.parent.parent
        self.identities = identities
        self.git = git
        self.cli = StellarCli(cfg, stellar_bin, base_env)
        self.execute = execute
        self.plan_path = plan_path
        self.log = log
        self.deployer = deployer
        if deployer is not None and not strkey.is_valid("account", deployer):
            raise ConfigError("--deployer-address must be a public account strkey (G...)")
        if salt_namespace is not None and not NAMESPACE_RE.match(salt_namespace):
            raise ConfigError("--salt-namespace must look like v2, v2-scn-c, v2-scn-c-r2 ...")
        self.salt_namespace = salt_namespace
        self.acknowledge_unknown = list(acknowledge_unknown or [])
        self.parameters = dict(parameters or {})
        for k, v in self.parameters.items():
            if not PARAM_NAME_RE.match(k) or not PARAM_VALUE_RE.match(str(v)):
                raise ConfigError(f"invalid run parameter {k}={v} (unsigned integers only)")
        path_env = (base_env or {}).get("PATH") if base_env is not None else None
        self.toolchain = {"stellar_bin_sha256": binary_fingerprint(stellar_bin, path_env)}
        self.manifest_path = self.run_dir / "manifest.json"
        self.manifest: dict = {}
        self._side_effect_started = False
        # Terminal confirmation of writes. No implicit network access: without an
        # explicit confirmer (the CLI wires getTransaction only with --execute)
        # every write ends `unknown` and needs reconciliation.
        self.confirmer = confirmer if confirmer is not None else _no_confirmer
        self.git_refresh = git_refresh
        self.sleep = sleep
        self.confirm_attempts = confirm_attempts
        self.confirm_interval_s = confirm_interval_s

    @property
    def guard(self) -> WriteGuard:
        return WriteGuard(self.plan, self.execute, self.cfg, self.git, self.manifest)

    # manifest handling --------------------------------------------------
    def _open(self, resume: bool, allow_commit_change: bool) -> None:
        if resume:
            self.manifest = mf.load(self.manifest_path)
            gone = self.manifest.get("abandoned")
            if gone:
                raise ManifestError(f"run {self.run_dir.name} was abandoned at {gone.get('at')}: it never writes or resumes "
                                    "again (I-04); its namespace stays occupied and its possible effects are not undone; "
                                    "reconcile its attempts if a terminal answer exists, otherwise start a new run")
            mf.require_valid(
                self.manifest,
                plan=self.plan,
                plan_sha256=self.plan_sha256,
                cfg=self.cfg,
                git_commit=self.git.get("commit"),
                allow_commit_change=allow_commit_change,
                repo_root=self.cfg.repo_root,
                run_id=self.run_dir.name,
                strict=True,
            )
            recorded = (self.manifest.get("deployer") or {}).get("address")
            if self.deployer and recorded and self.deployer != recorded:
                raise ManifestError("deployer address differs from the one that started this run; start a new run")
            if self.deployer and not recorded:
                if mf.writes_started(self.manifest):
                    raise ManifestError("cannot set the deployer after network writes started")
                self.manifest["deployer"] = {"address": self.deployer, "confirmed_at": None}
            resolve_namespace(self.plan, self.salt_namespace, self.manifest.get("salt_namespace"), existing_run=True)
            acks = self._other_runs_guard(self.manifest.get("acknowledged_unknown") or [])
            if acks:
                self.manifest.setdefault("acknowledged_unknown", []).extend(acks)
                self.event("acknowledged_unknown", runs=[a["run_id"] for a in acks],
                           attempts=[ack_token({"run_id": a["run_id"], **i}) for a in acks for i in a["attempts"]])
                self.save()
            if self.parameters and self.parameters != (self.manifest.get("parameters") or {}):
                raise ManifestError("run parameters cannot change on resume; start a new run")
            old_bin = (self.manifest.get("toolchain") or {}).get("stellar_bin_sha256")
            new_bin = self.toolchain.get("stellar_bin_sha256")
            if old_bin and new_bin and old_bin != new_bin:
                raise ManifestError("stellar CLI binary changed since this run started; start a new run")
            self._recheck_succeeded()
            self.event("resumed")
        else:
            if self.manifest_path.exists():
                raise ManifestError("run directory already has a manifest; use --resume")
            ns = resolve_namespace(self.plan, self.salt_namespace)
            if ns is not None:
                taken = [r for r in namespace_runs(self.state_dir, ns, mf.sha256_text(self.cfg.passphrase))
                         if r != self.run_dir.name]
                if taken:
                    raise ManifestError(f"salt namespace {ns!r} already used by run(s) {', '.join(taken)} on this network "
                                        f"(same instances); give each scenario/repetition its own namespace")
            acks = self._other_runs_guard([])
            self.manifest = mf.new_manifest(
                self.run_dir.name, self.plan, self.plan_sha256, self.plan_path, self.cfg, self.git,
                deployer=self.deployer, toolchain=self.toolchain, salt_namespace=ns, parameters=self.parameters,
            )
            if acks:
                self.manifest["acknowledged_unknown"] = acks
                self.event("acknowledged_unknown", runs=[a["run_id"] for a in acks],
                           attempts=[ack_token({"run_id": a["run_id"], **i}) for a in acks for i in a["attempts"]])
            self.save()
        for sub in ("wasm", "fetched", "specs", "logs"):
            (self.run_dir / sub).mkdir(mode=0o700, exist_ok=True)

    def _ack_tokens(self):
        """--acknowledge-unknown values: RUN_ID (every uncertain attempt of
        that run, as it is now) or RUN_ID/STEP#N[@HASH|@none] (exactly one)."""
        whole, exact = set(), []
        for tok in self.acknowledge_unknown:
            m = ACK_TOKEN_RE.match(str(tok))
            if not m:
                raise ConfigError(f"--acknowledge-unknown {tok!r}: expected RUN_ID or RUN_ID/STEP#ATTEMPT[@TX_HASH|@none]")
            if m.group("step") is None:
                whole.add(m.group("run"))
            else:
                exact.append((tok, m.group("run"), m.group("step"), int(m.group("attempt")), m.group("hash")))
        return whole, exact

    def _other_runs_guard(self, recorded: List[dict], *, consume: bool = True) -> List[dict]:
        """I-04, on creation, on resume AND before every write (consume=False):
        each uncertain attempt of another run on this network must be
        acknowledged explicitly. `recorded` are the acknowledgements this run
        already holds; one covers only the attempt it names (run, step,
        attempt, start, hash), never a later attempt of the same step. A run
        actively writing (live lock) is refused outright. Returns the new
        acknowledgements (consume=True)."""
        found = {r: v for r, v in uncertain_runs(self.state_dir, mf.sha256_text(self.cfg.passphrase)).items()
                 if r != self.run_dir.name}
        active = sorted(r for r, v in found.items() if v["in_progress"])
        refuse = ManifestError if consume else NetworkWriteRefused
        if active:
            raise refuse(
                "run(s) " + ", ".join(f"{r} (pid {found[r]['active_pid']}: {', '.join(found[r]['in_progress'])})"
                                      for r in active) + " are writing right now (live run lock); a write in flight "
                "is neither unknown nor acknowledgeable: wait for it to end, then re-evaluate (I-04)")
        held = set()
        held_steps = set()
        for a in recorded:
            if a.get("binding") != ACK_BINDING:
                continue  # legacy (run, step) acknowledgement: binds no attempt, covers nothing
            for ident in a.get("attempts") or []:
                held.add(identity_key({"run_id": a.get("run_id"), **ident}))
                held_steps.add((a.get("run_id"), ident.get("step")))
        pending: Dict[str, List[tuple]] = {}
        for r, v in found.items():
            items = [(s, v["attempts"][s], "interrupted" if s in v["interrupted"] else "unknown")
                     for s in v["unknown"] + v["interrupted"]]
            items = [it for it in items if identity_key(it[1]) not in held]
            if items:
                pending[r] = items

        def label(r, items):
            parts = []
            for s, ident, cond in items:
                tx = (ident.get("tx_hash") or "")[:12] or "no hash"
                parts.append(f"{s} interrupted" if cond == "interrupted" else s)
                parts[-1] += f" [attempt {ident.get('attempt')}, {tx}; token {ack_token(ident)}]"
            return f"{r}{' (abandoned)' if found[r]['abandoned'] else ''} ({', '.join(parts)})"

        if not consume:
            if pending:
                raise NetworkWriteRefused(
                    "network write refused: new uncertain write(s) appeared in run(s) "
                    + ", ".join(label(r, pending[r]) for r in sorted(pending))
                    + " after this run was opened (I-04); resume to re-evaluate and acknowledge them explicitly")
            return []
        whole, exact = self._ack_tokens()
        covered: Dict[str, List[tuple]] = {}
        refused_whole = []
        used = set()
        for r, items in pending.items():
            for it in items:
                s, ident, _ = it
                named = [e for e in exact if _token_names(e, ident)]
                used.update(e[0] for e in named)
                if named:
                    covered.setdefault(r, []).append(it)
                elif r in whole:
                    if (r, s) in held_steps:
                        refused_whole.append(ident)  # a NEW attempt of a step already acknowledged
                    else:
                        covered.setdefault(r, []).append(it)
        if refused_whole:
            raise ManifestError(
                "a new uncertain attempt of a step already acknowledged by this run needs the attempt-specific "
                "token, a bare RUN_ID is not enough (I-04): " + ", ".join(
                    f"--acknowledge-unknown {ack_token(i)}" for i in refused_whole))
        unmatched = [e[0] for e in exact if e[0] not in used]
        if unmatched:
            raise ConfigError("--acknowledge-unknown names no unacknowledged uncertain attempt: " + ", ".join(unmatched)
                              + " (an earlier attempt cannot be acknowledged for a later one)")
        missing = sorted(r for r in pending if len(covered.get(r, [])) != len(pending[r]))
        if missing:
            raise ManifestError(
                "run(s) " + ", ".join(label(r, [it for it in pending[r] if it not in covered.get(r, [])]) for r in missing)
                + " have writes of UNKNOWN outcome on this network "
                "(I-04; an interrupted `running` write of a dead run counts as unknown). Abandoning a run does not undo "
                "them: reconcile with a terminal response, or acknowledge explicitly with --acknowledge-unknown RUN_ID "
                "or the attempt token (recorded in this run's manifest, bound to that attempt only)")
        stray = sorted(set(whole) - set(pending))
        if stray:
            raise ConfigError(f"--acknowledge-unknown names run(s) without unknown writes: {', '.join(stray)}")
        stamp = mf.now()
        return [{"run_id": r, "steps": [s for s, _, _ in covered[r]],
                 "attempts": [{"step": s, "attempt": i.get("attempt"), "started_at": i.get("started_at"),
                               "tx_hash": i.get("tx_hash"), "condition": c} for s, i, c in covered[r]],
                 "binding": ACK_BINDING, "at": stamp, "note": ACK_NOTE} for r in sorted(covered)]

    def _recheck_succeeded(self) -> None:
        """On resume, re-apply every expectation of already succeeded steps."""
        ctx = Context(self.cfg, self.manifest, self.run_dir, self.identities, self.plan)
        for spec in self.plan["steps"]:
            state = mf.step(self.manifest, spec["id"])
            if state["status"] != "succeeded":
                continue
            for key, template in (spec.get("expect") or {}).items():
                try:
                    wanted = ctx.resolve(template)
                except (ManifestError, ConfigError) as exc:
                    raise ManifestError(f"{spec['id']}: expectation cannot be re-evaluated on resume ({exc})")
                if str(state["outputs"].get(key)) != wanted:
                    raise ManifestError(f"{spec['id']}: recorded output {key} no longer matches its expectation")
            for key, template in (spec.get("expect_json") or {}).items():
                if not json_matches(state["outputs"].get(key), ctx.resolve(template)):
                    raise ManifestError(f"{spec['id']}: recorded value {key} no longer matches its expectation")

    def save(self) -> None:
        mf.save(self.manifest_path, self.manifest)

    def event(self, name: str, **data) -> None:
        self.manifest.setdefault("history", []).append({"at": mf.now(), "event": name, **data})

    # execution ------------------------------------------------------------
    def run(self, resume: bool = False, retry_failed: bool = False, allow_commit_change: bool = False) -> dict:
        ensure_private_dir(self.run_dir)  # owner-only run state (manifest, logs, fetched bytes)
        with mf.run_lock(self.run_dir):
            if self.execute:
                # One writer per state directory: two runs never submit concurrently.
                with mf.run_lock(self.state_dir, ".writes.lock"):
                    return self._run_all(resume, retry_failed, allow_commit_change)
            return self._run_all(resume, retry_failed, allow_commit_change)

    def _run_all(self, resume, retry_failed, allow_commit_change) -> dict:
        self._open(resume, allow_commit_change)
        for spec in self.plan["steps"]:
            self._run_step(spec, retry_failed)
        self.event("completed")
        self.save()
        return self.manifest

    def _pre_write_checks(self, spec: dict) -> None:
        if self.git_refresh is not None:
            self.git = self.git_refresh()  # the tree must still be clean right before writing (D-09)
        registry = self.manifest.get("artifacts")
        if registry:
            problems = verify_artifacts(registry, self.cfg.repo_root)
            if problems:
                raise NetworkWriteRefused(f"network write refused for step {spec['id']}: artifacts changed: " + "; ".join(problems))
        problems = mf.validate(self.manifest, plan=self.plan, plan_sha256=self.plan_sha256, cfg=self.cfg,
                               git_commit=self.git.get("commit"), repo_root=self.cfg.repo_root, run_id=self.run_dir.name,
                               strict=True)
        if problems:
            raise NetworkWriteRefused(f"network write refused for step {spec['id']}: manifest inconsistent: " + "; ".join(problems))
        if self.manifest.get("abandoned"):
            raise NetworkWriteRefused(f"network write refused for step {spec['id']}: this run was abandoned (I-04)")
        # I-04 again right before EVERY write: an uncertain attempt that appeared
        # in another run after this one was opened is never covered silently.
        self._other_runs_guard(self.manifest.get("acknowledged_unknown") or [], consume=False)
        self.guard.check(spec["id"])

    def _run_step(self, spec: dict, retry_failed: bool) -> None:
        state = mf.step(self.manifest, spec["id"])
        state.setdefault("attempts_log", [])
        status = state["status"]
        if status == "succeeded":
            self.log(f"skip {spec['id']} (already succeeded)")
            return
        if status == "blocked" or spec.get("blocked_by"):
            state["status"] = "blocked"
            self.event("blocked", step=spec["id"], blocked_by=spec.get("blocked_by", []))
            self.save()
            raise Blocked(f"step {spec['id']} blocked by: {', '.join(spec.get('blocked_by', []))}")
        if status == "running":
            presubmit = spec.get("network") == "write" and submission_not_started(state)
            if state["attempts_log"]:
                state["attempts_log"][-1].update(status="interrupted", finished_at=mf.now())
            if presubmit:
                # Interrupted BEFORE any process able to sign was spawned (durable
                # marker): provably not submitted, so the write is repeated like
                # an offline step, through every pre-write check again.
                state["status"] = "pending"
                self.event("rerun_after_presubmission_interrupt", step=spec["id"], attempt=state["attempts"])
                self.save()
            elif spec.get("network") == "write":
                state["status"] = "unknown"
                self.event("interrupted_write", step=spec["id"])
                self.save()
                raise ReconcileRequired(
                    f"step {spec['id']} was interrupted during a network write; verify with getTransaction / the "
                    "explorer and run `mt7 deploy reconcile` before resuming"
                )
            else:
                state["status"] = "pending"  # offline/read-only: safe to repeat
                self.event("rerun_after_interrupt", step=spec["id"])
            status = "pending"
        if status == "unknown":
            raise ReconcileRequired(f"step {spec['id']} has unknown outcome; run `mt7 deploy reconcile`")
        if status == "pending" and state.get("requires_explicit_retry"):
            if not retry_failed:
                raise CommandFailed(f"step {spec['id']} was reconciled as not submitted; a new submission needs an "
                                    "explicit --retry-failed (never automatic)")
            self.event("retry_after_not_submitted", step=spec["id"])
            state["requires_explicit_retry"] = False
        if status in ("failed", "failed_onchain"):
            if not retry_failed:
                raise CommandFailed(f"step {spec['id']} previously {status}; inspect logs, then use --retry-failed")
            self.event("retry_after_" + status, step=spec["id"])
            state["status"] = "pending"
            state["outputs"] = {}  # facts of the failed attempt stay in attempts_log
        for dep in spec.get("depends_on", []):
            if mf.step(self.manifest, dep)["status"] != "succeeded":
                raise ManifestError(f"step {spec['id']} cannot run: dependency {dep} not succeeded")
        if spec.get("network") == "write":
            self._pre_write_checks(spec)

        ctx = Context(self.cfg, self.manifest, self.run_dir, self.identities, self.plan)
        self._side_effect_started = False
        state["status"] = "running"
        state["attempts"] += 1
        state["started_at"] = mf.now()
        state["error"] = None
        attempt = {"attempt": state["attempts"], "started_at": state["started_at"], "finished_at": None,
                   "status": "running", "returncode": None, "tx_hash": None}
        if spec.get("network") == "write":
            attempt["submission"] = "not_started"
        state["attempts_log"].append(attempt)
        self.save()  # persisted BEFORE side effects: resume can detect interruption
        try:
            outputs = self._execute(spec, ctx, state, attempt)
            expect = spec.get("expect") or {}
            for key, template in expect.items():
                wanted = ctx.resolve(template)
                if str(outputs.get(key)) != wanted:
                    raise CommandFailed(f"step {spec['id']}: output {key} does not match expectation", returncode=0)
            for key, template in (spec.get("expect_json") or {}).items():
                if not json_matches(outputs.get(key), ctx.resolve(template)):
                    raise CommandFailed(f"step {spec['id']}: returned value {key} does not match expectation", returncode=0)
            if spec.get("network") == "write":
                outputs.update(self._confirm_terminal(spec, attempt, outputs))
        except TransactionFailed:
            state["finished_at"] = attempt["finished_at"] = mf.now()
            state["status"] = attempt["status"] = "failed_onchain"
            state["outputs"] = {"tx_hash": attempt["tx_hash"], "ledger": attempt["confirmation"]["ledger"]}
            state["error"] = {"type": "TransactionFailed", "message": "getTransaction: FAILED", "returncode": None}
            self.event("failed_onchain", step=spec["id"], tx_hash=attempt["tx_hash"])
            self.save()
            raise
        except (CommandFailed, ArtifactError, ManifestError, ConfigError, EvidenceError) as exc:
            state["finished_at"] = attempt["finished_at"] = mf.now()
            state["error"] = {
                "type": exc.__class__.__name__,
                "message": sanitize_text(str(exc).replace(str(self.run_dir), "<run_dir>").replace(str(self.cfg.repo_root), "."))[0],
                "returncode": getattr(exc, "returncode", None),
            }
            attempt["returncode"] = getattr(exc, "returncode", None)
            never_started = isinstance(exc, CommandFailed) and exc.returncode in (126, 127)
            if spec.get("network") == "write" and self._side_effect_started and not never_started:
                # The CLI may have submitted before failing (timeout, unparsable
                # output, mismatching hash). Never auto-retry: reconcile first.
                state["status"] = attempt["status"] = "unknown"
                self.event("write_outcome_unknown", step=spec["id"], tx_hash=attempt.get("tx_hash"))
                self.save()
                raise ReconcileRequired(
                    f"step {spec['id']}: network write ended with {exc.__class__.__name__}; outcome unknown, "
                    "verify with getTransaction / the explorer and run `mt7 deploy reconcile`"
                ) from exc
            state["status"] = attempt["status"] = "failed"
            self.event("failed", step=spec["id"])
            self.save()
            raise
        state["outputs"].update(outputs)
        state["status"] = attempt["status"] = "succeeded"
        state["finished_at"] = attempt["finished_at"] = mf.now()
        if spec.get("confirms") == "deployer":
            self.manifest["deployer"]["confirmed_at"] = state["finished_at"]
        self.event("succeeded", step=spec["id"])
        self.save()

    def _confirm_terminal(self, spec: dict, attempt: dict, outputs: dict) -> dict:
        """CLI success is not a fact: require getTransaction SUCCESS for the
        hash of THIS attempt. FAILED -> failed_onchain; anything else -> unknown."""
        tx_hash = attempt.get("tx_hash")
        if not tx_hash:
            raise CommandFailed(f"step {spec['id']}: the CLI printed no transaction hash; terminal confirmation impossible",
                                returncode=0)
        try:
            resp = collector.poll(self.confirmer, tx_hash, self.confirm_attempts, self.sleep, self.confirm_interval_s)
            term = collector.terminal_from_response(resp, tx_hash)
        except EvidenceError:
            raise
        except Exception as exc:  # transport failure: outcome uncertain
            raise CommandFailed(f"step {spec['id']}: confirmation failed ({exc.__class__.__name__})", returncode=0)
        digest = collector.store_response(self.run_dir / "responses", resp)
        record = collector.build_record(run_id=self.manifest["run_id"], step=spec["id"], attempt=attempt["attempt"],
                                        network=self.manifest["network"], tx_hash=tx_hash, hash_source="cli_output",
                                        response=resp, bound_by="pipeline")
        bound = mf.bound_confirmations(self.manifest)
        for key in ("resp:" + record["response_sha256"], "tx:" + tx_hash):
            if key in bound and bound[key] != (spec["id"], attempt["attempt"]):
                raise CommandFailed(f"step {spec['id']}: {key.split(':')[0]} already bound to {bound[key][0]} attempt "
                                    f"{bound[key][1]}; refusing a reused proof", returncode=0)
        collector.store_record(self.run_dir / "confirmations", record)
        attempt["confirmation"] = {"method": "rpc:getTransaction", "status": term["status"], "ledger": term["ledger"],
                                   "latest_ledger": term["latest_ledger"], "response_sha256": digest,
                                   "record_sha256": record["record_sha256"], "record": record}
        if term["status"] == "FAILED":
            raise TransactionFailed(f"step {spec['id']}: transaction {tx_hash[:12]} confirmed FAILED in ledger {term['ledger']}")
        if term["status"] != "SUCCESS":
            raise CommandFailed(f"step {spec['id']}: transaction {tx_hash[:12]} not confirmed (status {term['status']})",
                                returncode=0)
        return {"tx_hash": tx_hash, "ledger": term["ledger"]}

    def _execute(self, spec: dict, ctx: Context, state: dict, attempt: dict) -> dict:
        if spec["kind"] == "builtin":
            params = ctx.resolve(spec.get("params", {}))
            return BUILTINS[spec["builtin"]](self, spec, params) or {}
        args = ctx.resolve(spec["stellar_args"])
        derived = EFFECT_TO_MODE[classify(args)]  # re-verified on the resolved argv
        if derived != spec.get("network", "none"):
            raise ConfigError(f"step {spec['id']}: resolved command effect {derived} differs from declaration")
        argv = self.cli.argv(args)
        state["command"] = _relativize(argv, self.cfg, self.run_dir)
        log_path = self.run_dir / "logs" / f"{spec['id']}.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if spec.get("network") == "write":
            # Durable BEFORE the spawn: from here on an interruption is uncertain.
            attempt["submission"] = "started"
            self.save()
        self._side_effect_started = True
        try:
            result = self.cli.run(args, timeout=int(spec.get("timeout_s", 600)))
        except CommandFailed as exc:
            attempt["tx_hash"] = tx_hash_in(exc.stderr_tail) if spec.get("network") == "write" else None
            log_path.write_text(f"exit={exc.returncode}\n--- stderr (sanitized tail) ---\n{exc.stderr_tail}\n", encoding="utf-8")
            raise
        log_path.write_text(
            f"exit=0\n--- stdout (sanitized tail) ---\n{tail(result.stdout)}\n--- stderr (sanitized tail) ---\n{tail(result.stderr)}\n",
            encoding="utf-8",
        )
        found = None
        if spec.get("network") == "write":
            # Persist the printed hash BEFORE interpreting the output: a
            # malformed stdout must never lose the hash printed on stderr.
            found = tx_hash_in(result.stderr, result.stdout)
            attempt["tx_hash"] = found
            self.save()
        outputs = capture(spec.get("capture") or {}, result.stdout, result.stderr, ctx)
        if found:
            outputs.setdefault("tx_hash", found)
        return outputs


def reconcile(manifest_path: Path, plan: dict, cfg: NetworkConfig, identities: Dict[str, str], step_id: str,
              outcome: str, outputs: Dict[str, str], note: str, basis: Optional[str] = None,
              terminal_response: Optional[dict] = None) -> dict:
    """Operator resolution of the CURRENT attempt of an `unknown` write step.

    Every outcome is bound to the last attempt and to a terminal getTransaction
    response supplied as data (the sanitized JSON result), never to a claim:

      succeeded       response status SUCCESS for the attempt's hash; every
                      original expectation of the step must hold.
      failed_onchain  response status FAILED for the attempt's hash.
      not_submitted   only basis `tx_expired_not_found`, and only when the
                      attempt recorded its validity window BEFORE submission
                      (valid_from/until_ledger) and a NOT_FOUND response covers
                      it (oldestLedger <= from, latestLedger > until). The
                      current CLI path records no window (I-04), so today this
                      outcome is unreachable by design. `never_signed` was
                      removed (Phase 2 R1): a missing printed hash proves nothing.
    The hash must be the one the CLI printed for this attempt; a hash supplied
    only by the operator is refused. A momentary absence on the explorer, or
    an isolated NOT_FOUND, is never proof of non-submission. Without a terminal
    answer the step stays `unknown` and is never re-sent automatically;
    abandoning the run does not undo a possible inclusion.
    """
    if outcome not in RECONCILE_OUTCOMES:
        raise ConfigError(f"outcome must be one of {RECONCILE_OUTCOMES}")
    if not note or not note.strip():
        raise ConfigError("a reconciliation note is required")
    run_dir = Path(manifest_path).parent
    with mf.run_lock(run_dir):
        manifest = mf.load(manifest_path)
        state = mf.step(manifest, step_id)
        spec = next((s for s in plan.get("steps", []) if s["id"] == step_id), None)
        if spec is None:
            raise ManifestError(f"step {step_id} is not in the deploy plan")
        if state["status"] != "unknown":
            raise ManifestError(f"step {step_id} is {state['status']}; only unknown steps can be reconciled")
        if not state.get("attempts_log"):
            raise ManifestError(f"step {step_id} has no attempt to reconcile")
        attempt = state["attempts_log"][-1]
        parsed: Dict[str, object] = {}
        for key, value in outputs.items():
            parsed[key] = int(value) if key.endswith("ledger") and str(value).isdigit() else value
            issue = mf.output_problem(key, parsed[key])
            if issue:
                raise ConfigError(issue)
        printed = attempt.get("tx_hash")
        tx_hash = printed
        if parsed.get("tx_hash") and parsed["tx_hash"] != printed:
            if printed:
                raise ConfigError(f"tx_hash differs from the hash printed by the CLI for attempt {attempt['attempt']}")
            raise ConfigError(f"no hash was recorded from the CLI for attempt {attempt['attempt']}: an operator-supplied "
                              "hash has no independent proof; the outcome stays unknown (start a new run)")
        resolution = {"at": mf.now(), "attempt": attempt["attempt"], "outcome": outcome, "basis": basis,
                      "note": sanitize_text(note)[0], "tx_hash": tx_hash, "ledger": None,
                      "response_sha256": None, "checked_ledger": None, "valid_until_ledger": None}
        term = record = None
        if terminal_response is not None:
            if not tx_hash:
                raise ConfigError(f"no hash was recorded from the CLI for attempt {attempt['attempt']}; a terminal response "
                                  "cannot be bound to it (the outcome stays unknown)")
            try:
                term = collector.terminal_from_response(terminal_response, tx_hash)
            except EvidenceError as exc:
                raise ConfigError(f"terminal response rejected: {exc}")
            record = collector.build_record(run_id=manifest["run_id"], step=step_id, attempt=attempt["attempt"],
                                            network=manifest["network"], tx_hash=tx_hash, hash_source="cli_output",
                                            response=terminal_response, bound_by="reconcile")
            bound = mf.bound_confirmations(manifest)
            for key in ("resp:" + record["response_sha256"], "tx:" + tx_hash):
                if key in bound and bound[key] != (step_id, attempt["attempt"]):
                    raise ConfigError(f"this {key.split(':')[0]} is already bound to {bound[key][0]} attempt {bound[key][1]} "
                                      "(a response cannot prove two attempts)")
            resolution["response_sha256"] = collector.store_response(run_dir / "responses", terminal_response)
            resolution["record_sha256"] = collector.store_record(run_dir / "confirmations", record)
        if outcome in ("succeeded", "failed_onchain"):
            want = "SUCCESS" if outcome == "succeeded" else "FAILED"
            if term is None or term["status"] != want:
                raise ConfigError(f"{outcome} requires a terminal getTransaction response with status {want} "
                                  "(--terminal-response FILE)")
            if "ledger" in parsed and parsed["ledger"] != term["ledger"]:
                raise ConfigError("--output ledger differs from the inclusion ledger of the terminal response")
            parsed.update(tx_hash=tx_hash, ledger=term["ledger"])
            resolution["ledger"] = term["ledger"]
        if outcome == "succeeded":
            merged = {**state.get("outputs", {}), **parsed}
            missing = [k for k in spec.get("required_outputs", []) if k not in merged]
            if missing:
                raise ConfigError("succeeded requires the step's outputs: " + ", ".join(missing))
            ctx = Context(cfg, manifest, run_dir, identities, plan)
            for key, template in (spec.get("expect") or {}).items():
                if str(merged.get(key)) != ctx.resolve(template):
                    raise ConfigError(f"reconciled output {key} does not satisfy the step expectation")
            state["outputs"] = merged
            state["status"] = "succeeded"
            state["finished_at"] = mf.now()
            attempt["confirmation"] = {"method": "rpc:getTransaction", "status": "SUCCESS", "ledger": term["ledger"],
                                       "latest_ledger": term["latest_ledger"], "response_sha256": resolution["response_sha256"],
                                       "record_sha256": record["record_sha256"], "record": record}
            if spec.get("confirms") == "deployer":
                manifest["deployer"]["confirmed_at"] = state["finished_at"]
        elif outcome == "failed_onchain":
            state["outputs"] = {**state.get("outputs", {}), **parsed}
            state["status"] = "failed_onchain"
            state["finished_at"] = mf.now()
            attempt["confirmation"] = {"method": "rpc:getTransaction", "status": "FAILED", "ledger": term["ledger"],
                                       "latest_ledger": term["latest_ledger"], "response_sha256": resolution["response_sha256"],
                                       "record_sha256": record["record_sha256"], "record": record}
        else:
            if basis not in NOT_SUBMITTED_BASES:
                raise ConfigError(f"not_submitted requires --basis one of {NOT_SUBMITTED_BASES}")
            # The validity window must have been fixed and recorded BEFORE the
            # submission (attempt.valid_from_ledger / valid_until_ledger): a
            # bound supplied afterwards proves nothing. mt7 records it only
            # when the submission path enforces it (none does today: I-04).
            v_from, v_until = attempt.get("valid_from_ledger"), attempt.get("valid_until_ledger")
            if not (isinstance(v_from, int) and isinstance(v_until, int)):
                raise ConfigError(f"attempt {attempt['attempt']} has no validity window recorded before submission; "
                                  "non-submission cannot be proven (the outcome stays unknown)")
            if "valid_until_ledger" in parsed and parsed["valid_until_ledger"] != v_until:
                raise ConfigError("--output valid_until_ledger differs from the bound recorded before submission")
            if term is None or term["status"] != "NOT_FOUND":
                raise ConfigError("tx_expired_not_found requires a NOT_FOUND terminal response (--terminal-response FILE)")
            if term["latest_ledger"] <= v_until:
                raise ConfigError("the response's latestLedger is not beyond the validity window; the transaction may still be included")
            oldest = terminal_response.get("oldestLedger")
            if not (isinstance(oldest, int) and oldest <= v_from):
                raise ConfigError("the RPC history (oldestLedger) does not cover the whole validity window")
            resolution.update(checked_ledger=term["latest_ledger"], valid_until_ledger=v_until)
            state["status"] = "pending"
            state["requires_explicit_retry"] = True
        attempt["resolution"] = resolution
        manifest.setdefault("history", []).append({"event": "reconciled", "step": step_id, **resolution})
        mf.save(manifest_path, manifest)
        return manifest


def abandon(manifest_path: Path, note: str) -> dict:
    """Operator decision (I-04): the run never writes or resumes again.

    Abandonment resolves NOTHING: its uncertain attempts stay uncertain for
    every other run on the network (they keep needing a terminal answer or an
    attempt-bound acknowledgement), its namespace stays occupied (same
    deployer + namespace = same contract ids) and a possible inclusion is not
    undone. Reconciling its attempts later stays allowed: it only records facts.
    Refused while a live process holds the run lock."""
    if not note or not note.strip():
        raise ConfigError("an abandonment note is required")
    run_dir = Path(manifest_path).parent
    with mf.run_lock(run_dir):
        manifest = mf.load(manifest_path)
        if manifest.get("abandoned"):
            raise ManifestError(f"run {run_dir.name} was already abandoned at {manifest['abandoned'].get('at')}")
        uncertain = [attempt_identity(run_dir.name, s) for s in manifest.get("steps", [])
                     if s.get("network") == "write" and (s.get("status") == "unknown" or
                                                         (s.get("status") == "running" and not submission_not_started(s)))]
        record = {"at": mf.now(), "note": sanitize_text(note)[0], "effect": ABANDON_NOTE,
                  "uncertain_attempts": [ack_token(i) for i in uncertain]}
        manifest["abandoned"] = record
        manifest.setdefault("history", []).append({"event": "abandoned", **record})
        mf.save(manifest_path, manifest)
        return manifest
