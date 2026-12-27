"""`mt7` command line. See docs/TASK-007-RUNBOOK.md."""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import PRODUCER
from . import artifacts as art
from . import evidence as ev
from . import manifest as mf
from . import pipeline as pl
from . import scenarios as scn
from . import strkey
from . import artifact_set as aset
from . import collector
from . import schemas
from . import wasm
from .config import default_paths, ensure_private_dir, load_network_config, repo_root_from_here, state_dir_problems
from .errors import EXIT_CODES, ConfigError, EvidenceError, ManifestError, MT7Error
from .preflight import LEVELS, Preflight, format_report


def _print_json(obj) -> None:
    print(json.dumps(obj, indent=2))


def _git(root: Path) -> dict:
    def run(*args):
        cp = subprocess.run(["git", *args], cwd=str(root), capture_output=True, text=True)
        return cp.returncode, cp.stdout.strip()

    try:
        code, commit = run("rev-parse", "HEAD")
    except FileNotFoundError:
        code, commit = 127, ""
    if code != 0:
        raise ConfigError("not a git checkout; runs must be tied to a commit "
                          "(a reproduction copy must include git metadata with a valid HEAD)")
    _, porcelain = run("status", "--porcelain")
    return {"commit": commit, "dirty": bool(porcelain)}


class Env:
    def __init__(self, args):
        self.root = Path(args.repo_root).resolve() if args.repo_root else repo_root_from_here()
        self.paths = default_paths(self.root)
        self.network_path = Path(args.network_config) if args.network_config else self.paths["network"]
        self.plan_path = Path(args.deploy_plan) if args.deploy_plan else self.paths["deploy_plan"]
        self.state_dir_override = Path(args.state_dir).resolve() if args.state_dir else None
        self._cfg = None

    @property
    def cfg(self):
        if self._cfg is None:
            self._cfg = load_network_config(self.network_path, self.root)
        return self._cfg

    @property
    def state_dir(self) -> Path:
        if self.state_dir_override is not None:
            problems = state_dir_problems(self.state_dir_override, self.root)
            if problems:
                raise ConfigError("; ".join(problems))
            return self.state_dir_override
        return self.cfg.state_dir

    def writable_state_dir(self) -> Path:
        """State dir for commands that write; the private default is created 0700."""
        if self.state_dir_override is None:
            ensure_private_dir(self.cfg.private_dir)
            ensure_private_dir(self.cfg.state_dir)
        else:
            ensure_private_dir(self.state_dir)  # explicit state dirs are owner-only too
        return self.state_dir

    def run_dir(self, run_id: str) -> Path:
        if not run_id or not ev.RUN_ID_RE.match(run_id):
            raise ConfigError("invalid run id (letters, digits, '.', '_', '-'; max 64)")
        return self.state_dir / "runs" / run_id

    def plan(self):
        return pl.load_plan(self.plan_path)

    def identities(self) -> dict:
        return json.loads(self.paths["identities"].read_text(encoding="utf-8"))

    def aliases(self) -> dict:
        return {i["role"]: i["alias"] for i in self.identities()["identities"]}


# commands -------------------------------------------------------------------

def cmd_preflight(env: Env, args) -> int:
    manifest_path = env.run_dir(args.run_id) / "manifest.json" if args.run_id else None
    report = Preflight(
        env.root,
        network_path=env.network_path,
        deploy_plan_path=env.plan_path,
        allow_version_drift=args.allow_version_drift,
        online=args.online,
        manifest_path=manifest_path,
    ).run()
    _print_json(report) if args.json else print(format_report(report))
    if not report["readiness"]["infrastructure_prepared"]["ready"]:
        return 3
    required = args.require or ("deployment_authorized" if args.require_deploy_ready else None)
    if required and not report["readiness"][required]["ready"]:
        print(f"mt7: required level {required} not reached", file=sys.stderr)
        return 4
    return 0


def cmd_network_check(env: Env, args) -> int:
    _print_json(env.cfg.public_view())
    return 0


def cmd_identities(env: Env, args) -> int:
    data = env.identities()
    prefix = data["alias_prefix"]
    roles = [i["role"] for i in data["identities"]]
    aliases = [i["alias"] for i in data["identities"]]
    problems = []
    if len(set(roles)) != len(roles) or len(set(aliases)) != len(aliases):
        problems.append("duplicate role or alias")
    problems += [f"alias {a} lacks prefix {prefix}" for a in aliases if not a.startswith(prefix)]
    required = {"deployer", "issuer", "holder", "nova", "ember", "atlas_fund", "vega_fund", "relayer"}
    if set(roles) != required:
        problems.append(f"roles must be exactly {sorted(required)}")
    if problems:
        raise ConfigError("identity plan invalid:\n  - " + "\n  - ".join(problems))
    if args.json:
        _print_json(data)
    else:
        print(f"{'role':<12} {'alias':<16} {'funding':<13} tx_source")
        for i in data["identities"]:
            print(f"{i['role']:<12} {i['alias']:<16} {i['funding']:<13} {i['tx_source']}")
        funded = sum(1 for i in data["identities"] if i["funding"] == "required")
        print(f"\n{funded} of {len(roles)} identities require funded Testnet accounts. No key exists yet (phase 1).")
    return 0


def cmd_contract_id(env: Env, args) -> int:
    try:
        print(strkey.contract_id_from_account(env.cfg.passphrase, args.deployer, args.salt))
    except ValueError as exc:
        raise ConfigError(str(exc))
    return 0


def cmd_artifacts_register(env: Env, args) -> int:
    mapping = {}
    for item in args.role:
        role, sep, path = item.partition("=")
        if not sep:
            raise ConfigError("--role expects ROLE=PATH")
        mapping[role] = Path(path)
    registry = art.register(mapping, env.root, env.cfg.max_wasm_bytes)
    text = json.dumps(registry, indent=2) + "\n"
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


def cmd_artifacts_verify(env: Env, args) -> int:
    registry = json.loads(Path(args.registry).read_text(encoding="utf-8"))
    problems = art.verify(registry, env.root)
    if problems:
        raise art.ArtifactError("artifact verification failed:\n  - " + "\n  - ".join(problems))
    print("artifacts verified")
    return 0


def cmd_artifacts_import_set(env: Env, args) -> int:
    ref = {"task": args.task, "document": args.source_document, "expected_list": args.expected_label or Path(args.expected).name}
    m = aset.import_set(args.set_id, Path(args.source), Path(args.expected), env.paths["infra"], ref)
    for role, e in sorted(m["artifacts"].items()):
        print(f"  {role:<14} {e['sha256']}  {e['size_bytes']:>6} B  ctor={[i[0] for i in e['constructor']]}  protocol={e['protocol']}")
    print(f"artifact set {args.set_id} imported (status {m['status']})")
    return 0


def cmd_artifacts_check_set(env: Env, args) -> int:
    toolchain = json.loads(env.paths["toolchain"].read_text(encoding="utf-8"))
    problems = aset.verify_set(env.paths["infra"], args.set_id, toolchain)
    if problems:
        raise art.ArtifactError(f"artifact set {args.set_id} invalid:\n  - " + "\n  - ".join(problems))
    print(f"artifact set {args.set_id}: bytes, module, ABI, constructors, protocol and toolchain metadata verified")
    return 0


def cmd_artifacts_import_package(env: Env, args) -> int:
    ref = {"task": args.task, "document": args.source_document, "package_path": args.package_label or Path(args.package).name}
    m = aset.import_package(args.set_id, Path(args.package), env.paths["infra"], args.sums_sha256, ref,
                            events_schema_version=args.events_schema_version)
    for role, e in sorted(m["artifacts"].items()):
        print(f"  {role:<14} {e['sha256']}  {e['size_bytes']:>6} B  ctor={[i[0] for i in e['constructor']]}")
    p = m["package"]
    print(f"package {p['name']} {p['version']} ({p['task']}, {p['status']}, network_validated={p['network_validated']}): "
          f"{p['files_verified']} files verified, SHA256SUMS {p['sha256sums_sha256'][:16]}; imported as {args.set_id}")
    return 0


def cmd_abi(env: Env, args) -> int:
    info = wasm.inspect_contract(Path(args.wasm).read_bytes())
    if args.action == "extract":
        abi = wasm.normalize_abi(info["spec"], args.abi_format)
        print(aset.canonical({"abi": abi, "env_meta": info["env_meta"], "meta": info["meta"]}), end="")
        return 0
    ref = json.loads(Path(args.reference).read_text(encoding="utf-8"))
    abi = wasm.normalize_abi(info["spec"], wasm.detect_format(ref))
    diffs = wasm.abi_differences(ref, abi)
    if diffs:
        raise art.ArtifactError("ABI differs from the reference:\n  - " + "\n  - ".join(diffs))
    print("ABI identical to the reference")
    return 0


def cmd_deploy_plan(env: Env, args) -> int:
    plan, sha = pl.load_plan(env.plan_path)
    print(f"plan sha256={sha[:16]} phase={plan.get('phase')} network_writes_allowed={plan['network_writes_allowed']}")
    for s in plan["steps"]:
        blocked = ",".join(s.get("blocked_by", []))
        print(f"  {s['id']:<30} {s['kind']:<8} net={s.get('network', 'none'):<5} {'BLOCKED ' + blocked if blocked else 'ready'}")
    return 0


def _pipeline(env: Env, args, run_id: str) -> pl.Pipeline:
    plan, sha = env.plan()
    try:
        rel_plan = str(env.plan_path.resolve().relative_to(env.root))
    except ValueError:
        rel_plan = env.plan_path.name
    git = _git(env.root)
    state = env.writable_state_dir()
    return pl.Pipeline(
        plan,
        sha,
        env.cfg,
        state / "runs" / env.run_dir(run_id).name,
        env.aliases(),
        git,
        stellar_bin=args.stellar_bin,
        execute=getattr(args, "execute", False),
        plan_path=rel_plan,
        log=lambda m: print(m, file=sys.stderr),
        deployer=getattr(args, "deployer_address", None),
        state_dir=state,
        git_refresh=lambda: _git(env.root),
        confirmer=collector.rpc_confirmer(env.cfg) if getattr(args, "execute", False) else None,
        salt_namespace=getattr(args, "salt_namespace", None),
        parameters=_params(getattr(args, "param", None)),
        acknowledge_unknown=getattr(args, "acknowledge_unknown", None),
    )


def _params(items) -> dict:
    out = {}
    for item in items or []:
        key, sep, value = item.partition("=")
        if not sep:
            raise ConfigError("--param expects NAME=VALUE")
        out[key] = value
    return out


def cmd_deploy_run(env: Env, args) -> int:
    run_id = args.run_id or _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + _git(env.root)["commit"][:8]
    pipe = _pipeline(env, args, run_id)
    print(f"run_id={run_id}", file=sys.stderr)
    pipe.run(resume=False)
    print(f"run {run_id} completed")
    return 0


def cmd_deploy_resume(env: Env, args) -> int:
    pipe = _pipeline(env, args, args.run_id)
    pipe.run(resume=True, retry_failed=args.retry_failed, allow_commit_change=args.allow_commit_change)
    print(f"run {args.run_id} completed")
    return 0


def cmd_deploy_status(env: Env, args) -> int:
    m = mf.load(env.run_dir(args.run_id) / "manifest.json")
    print(f"deployer={(m.get('deployer') or {}).get('address')} confirmed={(m.get('deployer') or {}).get('confirmed_at')}")
    if m.get("abandoned"):
        print(f"ABANDONED at {m['abandoned']['at']}: never writes or resumes again")
    for s in m["steps"]:
        last = (s.get("attempts_log") or [{}])[-1]
        tx = f" tx={last['tx_hash'][:12]}" if last.get("tx_hash") else ""
        sub = f" submission={last['submission']}" if last.get("submission") and s["status"] in ("running", "unknown") else ""
        print(f"  {s['id']:<30} {s['status']:<14} attempts={s['attempts']}{tx}{sub}")
    return 0


def cmd_deploy_abandon(env: Env, args) -> int:
    m = pl.abandon(env.run_dir(args.run_id) / "manifest.json", args.note)
    gone = m["abandoned"]
    print(f"run {args.run_id} abandoned: it never writes or resumes again; nothing is undone")
    for tok in gone["uncertain_attempts"]:
        print(f"  still uncertain for every other run: {tok}")
    return 0


def cmd_deploy_uncertain(env: Env, args) -> int:
    """Offline: uncertain writes of every run on this network (I-04), with the
    attempt tokens accepted by --acknowledge-unknown."""
    found = pl.uncertain_runs(env.state_dir, mf.sha256_text(env.cfg.passphrase))
    out = {}
    for run, v in found.items():
        out[run] = {"abandoned": v["abandoned"], "active_pid": v["active_pid"], "in_progress": v["in_progress"],
                    "attempts": [{"step": s, "condition": "interrupted" if s in v["interrupted"] else "unknown",
                                  "attempt": i["attempt"], "tx_hash": i["tx_hash"], "token": pl.ack_token(i)}
                                 for s, i in v["attempts"].items()]}
    _print_json(out)
    return 0


def cmd_deploy_predict(env: Env, args) -> int:
    """Offline: salts and contract ids a run would produce (public data only)."""
    plan, _ = env.plan()
    manifest_path = env.run_dir(args.run_id) / "manifest.json"
    if manifest_path.exists():  # existing run: exactly what was persisted (N-01)
        recorded = mf.load(manifest_path)
        ns = pl.resolve_namespace(plan, args.salt_namespace, recorded.get("salt_namespace"), existing_run=True)
        source = "run_manifest"
        rec_dep = (recorded.get("deployer") or {}).get("address")
        if rec_dep and rec_dep != args.deployer_address:
            raise ManifestError("deployer address differs from the one recorded for this run")
    else:
        ns = pl.resolve_namespace(plan, args.salt_namespace)
        source = "explicit" if args.salt_namespace else "plan_default"
        taken = pl.namespace_runs(env.state_dir, ns, mf.sha256_text(env.cfg.passphrase)) if ns else []
        if taken:
            raise ManifestError(f"salt namespace {ns!r} already used by run(s) {', '.join(taken)}; choose another")
    out = {"run_id": args.run_id, "salt_namespace": ns, "namespace_source": source, "deployer": args.deployer_address,
           "network": "testnet", "contracts": {}}
    for role in plan.get("deployment_order") or sorted(plan.get("contracts", {})):
        salt = pl.salt_for(plan, role, args.run_id, ns)
        try:
            cid = strkey.contract_id_from_account(env.cfg.passphrase, args.deployer_address, salt)
        except ValueError as exc:
            raise ConfigError(str(exc))
        out["contracts"][role] = {"salt": salt, "contract_id": cid}
        if plan.get("salt_scheme"):
            out["contracts"][role]["label"] = pl.salt_label(plan, role, ns)
    _print_json(out)
    return 0


def cmd_deploy_validate(env: Env, args) -> int:
    plan, sha = pl.load_plan(env.plan_path)
    m = mf.load(env.run_dir(args.run_id) / "manifest.json")
    mf.require_valid(m, plan=plan, plan_sha256=sha, cfg=env.cfg, git_commit=_git(env.root)["commit"], strict=True,
                     allow_commit_change=args.allow_commit_change, repo_root=env.root, run_id=args.run_id)
    print("manifest consistent")
    return 0


def cmd_deploy_reconcile(env: Env, args) -> int:
    outputs = {}
    for item in args.output or []:
        key, sep, value = item.partition("=")
        if not sep:
            raise ConfigError("--output expects KEY=VALUE")
        outputs[key] = value
    plan, _ = env.plan()
    response = None
    if args.terminal_response:
        try:
            response = json.loads(Path(args.terminal_response).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ConfigError(f"terminal response unreadable ({exc.__class__.__name__})")
        response = response.get("result", response) if isinstance(response, dict) else response
    pl.reconcile(env.run_dir(args.run_id) / "manifest.json", plan, env.cfg, env.aliases(), args.step, args.outcome,
                 outputs, args.note, basis=args.basis, terminal_response=response)
    print(f"step {args.step} reconciled as {args.outcome}")
    return 0


def cmd_scenarios(env: Env, args) -> int:
    spec = scn.load_spec(env.paths["scenarios"])
    problems = scn.check_spec(spec)
    if problems:
        raise ConfigError("scenario spec inconsistent with reference model:\n  - " + "\n  - ".join(problems))
    if args.action == "show":
        for sc in spec["scenarios"]:
            final = scn.run_scenario(spec, sc)["final"]
            print(f"{sc['id']}  {sc['title']}")
            for step in sc["steps"]:
                who = step.get("actor") or step.get("order", "")
                reason = f" ({step['reason']})" if step.get("reason") else ""
                print(f"     {step['n']}. {step['op']:<17} {who:<14} {step.get('amount', ''):>4}  -> {step['expect']}{reason}")
            print(f"     final: balance={final['holder_balance']} allowance={final['allowance']} "
                  f"recipients={json.dumps(final['recipients'], sort_keys=True)}")
    else:
        print(f"{len(spec['scenarios'])} scenarios consistent with the reference model")
    return 0


def _error_map(env: Env, path: Optional[str]):
    """Typed-error map (A-08); defaults to infra/testnet/error-map.v1.json."""
    p = Path(path) if path else env.paths["infra"] / "error-map.v1.json"
    if not p.exists():
        return None
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("map", data)


def cmd_evidence_validate(env: Env, args) -> int:
    failures = 0
    models = ev.model_steps(scn.load_spec(env.paths["scenarios"]))
    error_map = _error_map(env, args.error_map)
    for f in args.files:
        try:
            doc = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"{f}: unreadable ({exc.__class__.__name__})", file=sys.stderr)
            failures += 1
            continue
        problems = ev.validate_evidence(doc, allow_fixtures=args.allow_fixtures, error_map=error_map)
        if not problems:
            problems = ev.correspondence_problems(doc, models)
        if problems:
            failures += 1
            print(f"{f}: INVALID\n  - " + "\n  - ".join(problems), file=sys.stderr)
        else:
            print(f"{f}: valid ({doc['evidence_class']}{', FIXTURE' if doc.get('fixture') else ''})")
    if failures:
        raise EvidenceError(f"{failures} evidence file(s) invalid")
    return 0


def cmd_evidence_sanitize(env: Env, args) -> int:
    doc = json.loads(Path(args.input).read_text(encoding="utf-8"))
    clean = ev.sanitize_evidence(doc)
    Path(args.output).write_text(json.dumps(clean, indent=2) + "\n", encoding="utf-8")
    print(f"redactions={clean['sanitization']['redactions']}")
    return 0


def cmd_feed_build(env: Env, args) -> int:
    spec = scn.load_spec(env.paths["scenarios"])
    docs = ev.load_evidence_dir(Path(args.evidence_dir) if args.evidence_dir else None, args.allow_fixtures)
    feed = _technical_feed(env, args, spec, docs)
    Path(args.out).write_text(json.dumps(feed, indent=2) + "\n", encoding="utf-8")
    print(f"feed written: kind={feed['feed_kind']} evidence={feed['provenance_summary']['evidence_count']}")
    return 0


def _technical_feed(env: Env, args, spec, docs):
    manifests = [mf.load(env.run_dir(r) / "manifest.json") for r in (args.run_id or [])]
    plan, plan_sha = env.plan()
    error_map = _error_map(env, None)
    if error_map is None:
        raise EvidenceError("the versioned error map (infra/testnet/error-map.v1.json) is required to publish")
    return ev.build_feed(spec, docs, env.identities(), manifests, plan, env.cfg.explorer,
                         allow_fixtures=args.allow_fixtures, generated_at=args.generated_at,
                         error_map=error_map, plan_sha256=plan_sha, cfg=env.cfg)


def cmd_feed_publish(env: Env, args) -> int:
    """Public projection: only verified terminal confirmations; empty otherwise."""
    spec = scn.load_spec(env.paths["scenarios"])
    docs = ev.load_evidence_dir(Path(args.evidence_dir) if args.evidence_dir else None, args.allow_fixtures)
    problems = ev.verify_confirmations(docs, Path(args.responses_dir) if args.responses_dir else None)
    if problems:
        raise EvidenceError("confirmations not verifiable:\n  - " + "\n  - ".join(problems))
    public = ev.public_projection(_technical_feed(env, args, spec, docs))
    problems = ev.validate_feed(public, allow_fixtures=args.allow_fixtures, explorer=env.cfg.explorer, spec=spec, public=True)
    if problems:
        raise EvidenceError("public feed invalid:\n  - " + "\n  - ".join(problems))
    raw = (json.dumps(public, indent=2) + "\n").encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    out = Path(args.out)
    out.write_bytes(raw)  # digest and sidecar over the exact bytes written
    Path(str(out) + ".sha256").write_bytes(f"{digest}  {out.name}\n".encode("utf-8"))
    if args.deliver_dir:
        pointer = ev.deliver_feed(raw, Path(args.deliver_dir), spec=spec, allow_fixtures=args.allow_fixtures)
        print(f"delivered: {pointer['feed']} (pointer current.json replaced atomically)")
    print(f"public feed written: kind={public['feed_kind']} confirmed={public['provenance_summary']['evidence_count']} "
          f"sha256={digest[:16]}")
    return 0


def cmd_feed_validate(env: Env, args) -> int:
    try:
        raw = Path(args.file).read_bytes()
    except OSError as exc:
        raise EvidenceError(f"feed unreadable ({exc.__class__.__name__})")
    feed = ev._decode_feed_bytes(raw)
    problems = ev.validate_feed(feed, allow_fixtures=args.allow_fixtures, spec=scn.load_spec(env.paths["scenarios"]),
                                public=args.public)
    if args.digest:
        side = Path(str(args.file) + ".sha256")
        if not side.is_file() or (side.read_bytes().decode("utf-8", "replace").split() or [""])[0] != hashlib.sha256(raw).hexdigest():
            problems.append("file digest does not match its .sha256 sidecar")
    if problems:
        raise EvidenceError("feed invalid:\n  - " + "\n  - ".join(problems))
    print(f"feed valid (kind={feed['feed_kind']})")
    return 0


def cmd_feed_check_delivery(env: Env, args) -> int:
    problems = ev.check_delivery(Path(args.directory), spec=scn.load_spec(env.paths["scenarios"]), allow_fixtures=args.allow_fixtures)
    if problems:
        raise EvidenceError("delivery refused:\n  - " + "\n  - ".join(problems))
    print("delivery valid: pointer, digest, size and public feed verified")
    return 0


def cmd_schema(env: Env, args) -> int:
    directory = env.paths["schema_dir"]
    if args.action == "write":
        schemas.write_all(directory)
        print("schemas regenerated from code constants")
        return 0
    stale = [n for n, d in schemas.drift(directory).items() if d]
    if stale:
        raise ConfigError("committed schemas differ from the code: " + ", ".join(stale) + " (run `mt7 schema write`)")
    print("committed schemas match the code")
    return 0


def cmd_exit_codes(env: Env, args) -> int:
    for code, meaning in EXIT_CODES.items():  # noqa: B007
        print(f"{code:>3}  {meaning}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="mt7", description="Mandate TASK-007 Testnet infrastructure (" + PRODUCER + ")")
    p.add_argument("--repo-root", help=argparse.SUPPRESS)
    p.add_argument("--network-config", help="override infra/testnet/network.testnet.json")
    p.add_argument("--deploy-plan", help="override infra/testnet/deploy-plan.json")
    p.add_argument("--state-dir", help="override state dir (default <private>/state; must be outside the repository)")
    p.add_argument("--stellar-bin", default="stellar", help=argparse.SUPPRESS)
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("preflight", help="local read-only environment checks")
    s.add_argument("--online", action="store_true", help="also run read-only RPC checks")
    s.add_argument("--json", action="store_true")
    s.add_argument("--allow-version-drift", action="store_true")
    s.add_argument("--require", choices=LEVELS, help="exit 4 unless this readiness level is reached")
    s.add_argument("--require-deploy-ready", action="store_true", help="alias of --require deployment_authorized")
    s.add_argument("--run-id", help="evaluate deployment_confirmed against this run's manifest")
    s.set_defaults(fn=cmd_preflight)

    s = sub.add_parser("network", help="validate and print the public network config")
    s.set_defaults(fn=cmd_network_check)

    s = sub.add_parser("identities", help="print the identity plan (no keys)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_identities)

    s = sub.add_parser("contract-id", help="offline contract id derivation")
    s.add_argument("--deployer", required=True)
    s.add_argument("--salt", required=True)
    s.set_defaults(fn=cmd_contract_id)

    a = sub.add_parser("artifacts").add_subparsers(dest="action", required=True)
    s = a.add_parser("register")
    s.add_argument("--role", action="append", required=True, help="ROLE=PATH")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_artifacts_register)
    s = a.add_parser("verify")
    s.add_argument("--registry", required=True)
    s.set_defaults(fn=cmd_artifacts_verify)
    s = a.add_parser("import-set", help="import verified binaries into infra/testnet/artifacts/<set-id>")
    s.add_argument("--set-id", required=True)
    s.add_argument("--source", required=True, help="directory with <role>.wasm")
    s.add_argument("--expected", required=True, help="published expected list (sha256  file  size bytes)")
    s.add_argument("--expected-label", help="public name of the expected list recorded in the set")
    s.add_argument("--task", required=True)
    s.add_argument("--source-document", required=True)
    s.set_defaults(fn=cmd_artifacts_import_set)
    s = a.add_parser("import-package", help="import the official interface package (SHA256SUMS + manifest.json), read-only")
    s.add_argument("--set-id", required=True)
    s.add_argument("--package", required=True, help="package directory (e.g. dist/mandate-interfaces/v2)")
    s.add_argument("--package-label", help="public name of the package path recorded in the set")
    s.add_argument("--sums-sha256", required=True, help="pinned SHA-256 of the package SHA256SUMS")
    s.add_argument("--events-schema-version", type=int, required=True)
    s.add_argument("--task", required=True)
    s.add_argument("--source-document", required=True)
    s.set_defaults(fn=cmd_artifacts_import_package)
    s = a.add_parser("check-set", help="re-verify an artifact set from scratch (offline)")
    s.add_argument("--set-id", required=True)
    s.set_defaults(fn=cmd_artifacts_check_set)

    b = sub.add_parser("abi", help="offline ABI extraction from a WASM binary").add_subparsers(dest="action", required=True)
    s = b.add_parser("extract")
    s.add_argument("wasm")
    s.add_argument("--abi-format", type=int, default=2, choices=[1, 2])
    s.set_defaults(fn=cmd_abi)
    s = b.add_parser("diff")
    s.add_argument("reference")
    s.add_argument("wasm")
    s.set_defaults(fn=cmd_abi)

    d = sub.add_parser("deploy").add_subparsers(dest="action", required=True)
    d.add_parser("plan").set_defaults(fn=cmd_deploy_plan)
    s = d.add_parser("predict", help="offline: salts and contract ids for a deployer public address")
    s.add_argument("--run-id", required=True)
    s.add_argument("--deployer-address", required=True)
    s.add_argument("--salt-namespace", help="label namespace (default: the plan's salt_scheme.default_namespace, v2; "
                   "an existing run always uses its recorded namespace)")
    s.set_defaults(fn=cmd_deploy_predict)
    s = d.add_parser("run")
    s.add_argument("--run-id")
    s.add_argument("--deployer-address", help="deployer PUBLIC address (G...) used for id prediction")
    s.add_argument("--salt-namespace", help="salt label namespace (default from the plan: v2; one per scenario and "
                   "repetition, e.g. v2-scn-c, v2-scn-c-r2; v1 is reserved for the package reference instances)")
    s.add_argument("--param", action="append", help="run parameter NAME=VALUE (e.g. live_until_ledger)")
    s.add_argument("--acknowledge-unknown", action="append", metavar="RUN_ID[/STEP#N[@TX_HASH|@none]]",
                   help="start despite writes of UNKNOWN outcome in RUN_ID (I-04; an interrupted `running` write of a "
                   "dead run counts); bound to the exact attempts (run, step, attempt, start, hash) and recorded in "
                   "this run's manifest; never covers a later attempt; authorises no re-send; abandoning undoes nothing")
    s.add_argument("--execute", action="store_true", help="permit network writes (still needs plan + env locks)")
    s.set_defaults(fn=cmd_deploy_run)
    s = d.add_parser("resume")
    s.add_argument("--run-id", required=True)
    s.add_argument("--deployer-address")
    s.add_argument("--acknowledge-unknown", action="append", metavar="RUN_ID[/STEP#N[@TX_HASH|@none]]",
                   help="resume despite NEW uncertain attempts in RUN_ID (I-04 is re-evaluated on resume and before "
                   "every write; an attempt already acknowledged by this run is not asked again, a later attempt of "
                   "the same step needs its attempt token)")
    s.add_argument("--execute", action="store_true")
    s.add_argument("--retry-failed", action="store_true")
    s.add_argument("--allow-commit-change", action="store_true")
    s.set_defaults(fn=cmd_deploy_resume)
    for name, fn in (("status", cmd_deploy_status), ("validate", cmd_deploy_validate)):
        s = d.add_parser(name)
        s.add_argument("--run-id", required=True)
        s.add_argument("--allow-commit-change", action="store_true")
        s.set_defaults(fn=fn)
    s = d.add_parser("abandon", help="the run never writes or resumes again; resolves and undoes nothing (I-04)")
    s.add_argument("--run-id", required=True)
    s.add_argument("--note", required=True)
    s.set_defaults(fn=cmd_deploy_abandon)
    d.add_parser("uncertain", help="offline: uncertain writes of all runs and their attempt tokens (I-04)").set_defaults(
        fn=cmd_deploy_uncertain)
    s = d.add_parser("reconcile")
    s.add_argument("--run-id", required=True)
    s.add_argument("--step", required=True)
    s.add_argument("--outcome", required=True, choices=list(pl.RECONCILE_OUTCOMES))
    s.add_argument("--basis", choices=list(pl.NOT_SUBMITTED_BASES), help="required for not_submitted (only tx_expired_not_found)")
    s.add_argument("--output", action="append", help="KEY=VALUE (tx_hash, ledger, valid_until_ledger, outputs of the step)")
    s.add_argument("--terminal-response", help="sanitized getTransaction result (JSON) for the attempt's hash")
    s.add_argument("--note", required=True)
    s.set_defaults(fn=cmd_deploy_reconcile)

    s = sub.add_parser("scenarios")
    s.add_argument("action", choices=["check", "show"])
    s.set_defaults(fn=cmd_scenarios)

    e = sub.add_parser("evidence").add_subparsers(dest="action", required=True)
    s = e.add_parser("validate")
    s.add_argument("files", nargs="+")
    s.add_argument("--allow-fixtures", action="store_true")
    s.add_argument("--error-map", help="typed contract error map (default infra/testnet/error-map.v1.json, A-08)")
    s.set_defaults(fn=cmd_evidence_validate)
    s = e.add_parser("sanitize")
    s.add_argument("input")
    s.add_argument("output")
    s.set_defaults(fn=cmd_evidence_sanitize)

    f = sub.add_parser("feed").add_subparsers(dest="action", required=True)
    s = f.add_parser("build")
    s.add_argument("--evidence-dir")
    s.add_argument("--run-id", action="append", help="deployment run manifest(s) backing network evidence")
    s.add_argument("--out", required=True)
    s.add_argument("--allow-fixtures", action="store_true")
    s.add_argument("--generated-at", help=argparse.SUPPRESS)
    s.set_defaults(fn=cmd_feed_build)
    s = f.add_parser("validate")
    s.add_argument("file")
    s.add_argument("--allow-fixtures", action="store_true")
    s.add_argument("--public", action="store_true", help="require the public projection (terminal confirmations only)")
    s.add_argument("--digest", action="store_true", help="also check FILE.sha256")
    s.set_defaults(fn=cmd_feed_validate)
    s = f.add_parser("publish", help="public projection: verified terminal confirmations only (empty otherwise)")
    s.add_argument("--evidence-dir")
    s.add_argument("--responses-dir", help="sanitized getTransaction responses named <sha256>.json")
    s.add_argument("--run-id", action="append")
    s.add_argument("--out", required=True)
    s.add_argument("--allow-fixtures", action="store_true")
    s.add_argument("--generated-at", help=argparse.SUPPRESS)
    s.add_argument("--deliver-dir", help="also deliver: content-addressed file + atomic current.json pointer (C-01)")
    s.set_defaults(fn=cmd_feed_publish)
    s = f.add_parser("check-delivery", help="consumer-side check of a delivery directory (pointer, digest, public feed)")
    s.add_argument("directory")
    s.add_argument("--allow-fixtures", action="store_true")
    s.set_defaults(fn=cmd_feed_check_delivery)

    s = sub.add_parser("schema", help="check or regenerate the committed JSON Schemas")
    s.add_argument("action", choices=["check", "write"])
    s.set_defaults(fn=cmd_schema)

    sub.add_parser("exit-codes").set_defaults(fn=cmd_exit_codes)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(Env(args), args)
    except MT7Error as exc:
        print(f"mt7: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        tail = getattr(exc, "stderr_tail", "")
        if tail:
            print("--- command stderr (sanitized) ---\n" + tail, file=sys.stderr)
        return exc.exit_code
    except KeyboardInterrupt:
        print("mt7: interrupted; resume with `mt7 deploy resume --run-id ...`", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
