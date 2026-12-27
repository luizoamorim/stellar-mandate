"""Local preflight. Read-only: never installs, upgrades, generates keys, reads
identity files or creates the private directory. The optional online check
performs read-only JSON-RPC calls (getHealth, getNetwork, getLatestLedger)
and is off by default.

Readiness is reported as six indicators (R1 P0-01, Phase 2). The first four
are chained (each requires the previous one); `deployment_confirmed` requires
`configuration_validated` and a consistent manifest, independently of the
current authorisation (a past deployment stays recognisable after the locks
are closed again); `demonstration_ready` requires `deployment_confirmed` plus
the bootstrap and state checks. None of them is an authorisation by itself:
`deployment_authorized` still needs `--execute` per invocation and the
pipeline re-checks every lock before each write.

  infrastructure_prepared  tools, lockfile, network config, isolation
  contracts_built          the four role artifacts are well-formed Soroban
                           modules with the expected hashes, full reference
                           ABI, protocol and toolchain metadata (artifact set)
  configuration_validated  plan complete (no blocked/pending/incomplete step,
                           constructor ABI decided), exact toolchain, sources
                           of the four cdylib crates present (rebuild)
  deployment_authorized    plan unlocked, process unlock, reviewed RPC host,
                           clean tree, every planned identity alias present
  deployment_confirmed     a run manifest (--run-id) is consistent and every
                           upload/deploy/verification step succeeded
  demonstration_ready      deployment_confirmed + bootstrap and state checks

Check statuses:
  pass     requirement met
  warn     reproducibility risk, not blocking for infrastructure
  fail     not usable as configured
  blocked  waiting for an external dependency (e.g. Claude A artifacts)
  info     identification only
  skip     not evaluated in this mode
"""

from __future__ import annotations

import json
import platform
import subprocess
import sys
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Tuple

from . import PRODUCER
from .artifacts import WASM_MAGIC, WASM_VERSION_1
from .config import (
    LEGACY_IN_REPO,
    NetworkConfig,
    TESTNET_PASSPHRASE,
    default_paths,
    load_network_config,
    permission_problems,
)
from .errors import ConfigError
from .stellar_cli import scrubbed_env, scrubbed_names

STATUSES = ("pass", "warn", "fail", "blocked", "info", "skip")
LEVELS = (
    "infrastructure_prepared",
    "contracts_built",
    "configuration_validated",
    "deployment_authorized",
    "deployment_confirmed",
    "demonstration_ready",
)
REQUIRED_ROLES = ("demo_identity", "mandate_gate", "executor", "rwa_token")
MIN_WASM_BYTES = 64  # header (8 bytes) plus at least some sections


@dataclass
class Check:
    id: str
    status: str
    detail: str
    level: str = "infrastructure_prepared"
    data: Dict = field(default_factory=dict)


class Probe:
    """Side-effect boundary. Tests replace it with a fake."""

    def __init__(self, environ: Optional[Mapping[str, str]] = None):
        self.environ = dict(os.environ if environ is None else environ)

    def run(self, argv: List[str], cwd: Optional[Path] = None) -> Tuple[int, str, str]:
        try:
            cp = subprocess.run(
                argv,
                cwd=str(cwd) if cwd else None,
                env=scrubbed_env(self.environ),
                capture_output=True,
                text=True,
                timeout=60,
            )
            return cp.returncode, cp.stdout, cp.stderr
        except FileNotFoundError:
            return 127, "", f"{argv[0]}: not found"
        except subprocess.TimeoutExpired:
            return 124, "", "timeout"

    def exists(self, path: Path) -> bool:
        return Path(path).exists()

    def read_text(self, path: Path) -> str:
        return Path(path).read_text(encoding="utf-8")

    def read_bytes(self, path: Path) -> bytes:
        return Path(path).read_bytes()

    def python_version(self) -> Tuple[int, int, int]:
        return tuple(sys.version_info[:3])

    def platform(self) -> Dict[str, str]:
        return {"system": platform.system(), "machine": platform.machine(), "release": platform.release()}

    def rpc(self, cfg: NetworkConfig, method: str) -> dict:
        from .rpc import call

        return call(cfg, method)


def _version(text: str) -> Optional[str]:
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return m.group(0) if m else None


def _vt(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in v.split("."))


def parse_cargo_lock(text: str) -> Dict[str, List[str]]:
    versions: Dict[str, List[str]] = {}
    for block in text.split("[[package]]")[1:]:
        name = re.search(r'^name = "([^"]+)"', block, re.M)
        ver = re.search(r'^version = "([^"]+)"', block, re.M)
        if name and ver:
            versions.setdefault(name.group(1), []).append(ver.group(1))
    return versions


class Preflight:
    def __init__(
        self,
        repo_root: Path,
        network_path: Optional[Path] = None,
        toolchain_path: Optional[Path] = None,
        deploy_plan_path: Optional[Path] = None,
        probe: Optional[Probe] = None,
        allow_version_drift: bool = False,
        online: bool = False,
        private_dir: Optional[Path] = None,
        manifest_path: Optional[Path] = None,
    ):
        paths = default_paths(repo_root)
        self.root = Path(repo_root).resolve()
        self.network_path = network_path or paths["network"]
        self.toolchain_path = toolchain_path or paths["toolchain"]
        self.deploy_plan_path = deploy_plan_path or paths["deploy_plan"]
        self.probe = probe or Probe()
        self.allow_drift = allow_version_drift
        self.online = online
        self.private_dir = private_dir
        self.manifest_path = manifest_path
        self.checks: List[Check] = []
        self.cfg: Optional[NetworkConfig] = None
        self.plan: Optional[dict] = None
        self.plan_sha: Optional[str] = None
        self.git: Dict = {}

    # helpers -------------------------------------------------------------
    def add(self, cid: str, status: str, detail: str, level: str = "infrastructure_prepared", **data) -> Check:
        assert status in STATUSES and level in LEVELS
        check = Check(cid, status, detail, level, data)
        self.checks.append(check)
        return check

    def drift(self) -> str:
        return "warn" if self.allow_drift else "fail"

    # checks --------------------------------------------------------------
    def run(self) -> dict:
        self.check_environment()
        toolchain = self.load_toolchain()
        if toolchain:
            self.check_python(toolchain)
            self.check_rust(toolchain)
            self.check_wasm_target(toolchain)
            self.check_stellar(toolchain)
            self.check_cargo_lock(toolchain)
        self.check_toolchain_pin(toolchain)
        self.check_git()
        self.check_env_hygiene()
        self.check_network()
        self.check_isolation()
        self.load_plan()
        if self.online:
            self.check_online()
        else:
            self.add("network.online", "skip", "online RPC check not requested (use --online; read-only)")
        self.check_deployable_crates()
        self.check_artifacts()
        self.check_plan_completeness()
        self.check_toolchain_exact()
        self.check_authorization()
        self.check_confirmation()
        return self.report()

    def check_environment(self):
        self.add("env.platform", "info", "host platform", **self.probe.platform())

    def load_toolchain(self) -> Optional[dict]:
        try:
            return json.loads(self.probe.read_text(self.toolchain_path))
        except (OSError, json.JSONDecodeError) as exc:
            self.add("toolchain.config", "fail", f"cannot read toolchain reference: {exc.__class__.__name__}")
            return None

    def check_python(self, tc):
        have = ".".join(str(x) for x in self.probe.python_version())
        need = tc["python"]["min"]
        ok = _vt(have)[:2] >= _vt(need + ".0")[:2]
        self.add("tool.python", "pass" if ok else "fail", f"python {have} (min {need})", version=have)

    def check_rust(self, tc):
        for tool in ("rustc", "cargo"):
            code, out, _ = self.probe.run([tool, "--version"])
            if code != 0:
                self.add(f"tool.{tool}", "fail", f"{tool} not available (not installed automatically)")
                continue
            have = _version(out)
            need = tc[tool]["exact"]
            status = "pass" if have == need else self.drift()
            self.add(f"tool.{tool}", status, f"{tool} {have} (reference {need})", version=have, reference=need)

    def check_wasm_target(self, tc):
        target = tc["wasm_target"]
        code, out, _ = self.probe.run(["rustc", "--print", "sysroot"])
        if code != 0:
            self.add("tool.wasm_target", "fail", "cannot locate rustc sysroot")
            return
        sysroot = Path(out.strip())
        installed = self.probe.exists(sysroot / "lib" / "rustlib" / target)
        self.add(
            "tool.wasm_target",
            "pass" if installed else "fail",
            f"target {target} {'installed' if installed else 'missing (install manually: rustup target add ' + target + ')'}",
            target=target,
        )

    def check_stellar(self, tc):
        code, out, _ = self.probe.run(["stellar", "--version"])
        if code != 0:
            self.add("tool.stellar_cli", "fail", "stellar CLI not available (not installed automatically)")
            return
        lines = (out or "").splitlines()
        have = _version(lines[0] if lines else "")
        ref = tc["stellar_cli"]
        ok = have is not None and _vt(ref["min"]) <= _vt(have) < _vt(ref["max_exclusive"])
        status = "pass" if ok else self.drift()
        if ok and have != ref.get("tested"):
            status = "warn"
        self.add(
            "tool.stellar_cli",
            status,
            f"stellar {have} (accepted >= {ref['min']} < {ref['max_exclusive']}, tested {ref.get('tested')})",
            version=have,
        )
        xdr_line = next((l for l in lines if l.startswith("stellar-xdr")), "")
        xdr = _version(xdr_line)
        if xdr:
            good = _vt(xdr)[0] == tc["stellar_xdr"]["major"]
            self.add("tool.stellar_xdr", "pass" if good else self.drift(), f"stellar-xdr {xdr}", version=xdr)
        else:
            self.add("tool.stellar_xdr", "warn", "stellar-xdr version not reported by the CLI")

    def check_cargo_lock(self, tc):
        lock = self.root / "Cargo.lock"
        if not self.probe.exists(lock):
            self.add("deps.cargo_lock", "fail", "Cargo.lock missing; builds would not be reproducible")
            return
        versions = parse_cargo_lock(self.probe.read_text(lock))
        for crate, expected in tc["cargo_lock"].items():
            found = versions.get(crate, [])
            if found == [expected]:
                self.add(f"deps.{crate}", "pass", f"{crate} {expected} locked", version=expected)
            elif not found:
                self.add(f"deps.{crate}", "fail", f"{crate} absent from Cargo.lock (reference {expected})")
            else:
                self.add(
                    f"deps.{crate}", self.drift(), f"{crate} locked at {', '.join(found)} (reference {expected})"
                )

    def check_toolchain_pin(self, tc):
        """D-10: when rust-toolchain.toml exists it must pin the reference rustc."""
        path = self.root / "rust-toolchain.toml"
        if not self.probe.exists(path):
            self.add("deps.toolchain_pin", "info", "rust-toolchain.toml absent in this worktree (D-10: pinned by the TASK-004 tree, arrives with I-01)")
            return
        m = re.search(r'^\s*channel\s*=\s*"([^"]+)"', self.probe.read_text(path), re.M)
        want = (tc or {}).get("rustc", {}).get("exact")
        if m and m.group(1) == want:
            self.add("deps.toolchain_pin", "pass", f"rust-toolchain.toml pins {want}")
        else:
            self.add("deps.toolchain_pin", "fail", f"rust-toolchain.toml channel {m.group(1) if m else '?'} != reference {want}")

    def check_git(self):
        code, out, _ = self.probe.run(["git", "rev-parse", "HEAD"], cwd=self.root)
        if code != 0:
            self.add("env.git", "fail", "not a git checkout; runs and evidence must be tied to a commit "
                     "(copy the snapshot together with git metadata)")
            return
        commit = out.strip()
        _, branch, _ = self.probe.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=self.root)
        _, porcelain, _ = self.probe.run(["git", "status", "--porcelain"], cwd=self.root)
        dirty = bool(porcelain.strip())
        self.git = {"commit": commit, "dirty": dirty}
        self.add(
            "env.git",
            "warn" if dirty else "pass",
            f"commit {commit[:12]} on {branch.strip()}{' (uncommitted changes: writes and real evidence refused)' if dirty else ''}",
            commit=commit,
            branch=branch.strip(),
            dirty=dirty,
        )

    def check_env_hygiene(self):
        names = scrubbed_names(self.probe.environ)
        if names:
            self.add(
                "env.stellar_vars",
                "warn",
                "caller environment defines variables that mt7 strips before calling the CLI (values not shown)",
                names=names,
            )
        else:
            self.add("env.stellar_vars", "pass", "no STELLAR_*/SOROBAN_*/XDG_* variables in caller environment")

    def check_network(self):
        try:
            self.cfg = load_network_config(self.network_path, self.root, environ=self.probe.environ,
                                           private_dir=self.private_dir)
        except ConfigError as exc:
            self.add("network.config", "fail", str(exc))
            return
        self.add(
            "network.config",
            "pass",
            f"testnet via {self.cfg.rpc_host} (passphrase matches; RPC host {'reviewed' if self.cfg.rpc_reviewed else 'NOT reviewed'})",
            rpc_host=self.cfg.rpc_host,
            rpc_reviewed=self.cfg.rpc_reviewed,
        )

    def check_isolation(self):
        legacy = [p for p in LEGACY_IN_REPO if self.probe.exists(self.root / p)]
        if legacy:
            self.add("isolation.legacy_in_repo", "fail",
                     "credential/state locations inside the repository must not exist: " + ", ".join(legacy), legacy=legacy)
        else:
            self.add("isolation.legacy_in_repo", "pass", "no credential or state location inside the repository")
        if not self.cfg:
            self.add("isolation.private_dir", "skip", "network config invalid")
            return
        # load_network_config already enforced location, owner and modes.
        exists = self.probe.exists(self.cfg.private_dir)
        self.add(
            "isolation.private_dir",
            "pass" if exists else "info",
            "private directory outside every worktree, owner-only permissions" if exists
            else "private directory not created yet (expected before identities exist; never created by preflight)",
            exists=exists,
        )
        store = self.probe.exists(self.cfg.stellar_config_dir)
        self.add("isolation.identities", "info",
                 "isolated CLI identity store " + ("exists (contents not inspected)" if store else "not created yet"),
                 exists=store)

    def check_online(self):
        if not self.cfg:
            self.add("network.online", "skip", "network config invalid")
            return
        try:
            health = self.probe.rpc(self.cfg, "getHealth")
            net = self.probe.rpc(self.cfg, "getNetwork")
            latest = self.probe.rpc(self.cfg, "getLatestLedger")
        except Exception as exc:  # network errors are reported, never raised
            self.add("network.online", "fail", f"RPC unreachable or invalid response: {exc.__class__.__name__}")
            return
        same = net.get("passphrase") == TESTNET_PASSPHRASE
        proto, seq = net.get("protocolVersion"), latest.get("sequence")
        need = self._contract_protocol()
        reasons = []
        if health.get("status") != "healthy":
            reasons.append(f"health={health.get('status')}")
        if not same:
            reasons.append("passphrase MISMATCH")
        if not (isinstance(proto, int) and not isinstance(proto, bool)):
            reasons.append("protocolVersion missing")
        elif need is None:
            reasons.append("contract interface protocol unknown (artifact set missing)")
        elif proto < need:
            reasons.append(f"network protocol {proto} < contract interface protocol {need}")
        if not (isinstance(seq, int) and not isinstance(seq, bool) and seq > 0):
            reasons.append("latest ledger sequence missing or not positive")
        if latest.get("protocolVersion") not in (None, proto):
            reasons.append("getLatestLedger and getNetwork disagree on the protocol")
        self.add(
            "network.online",
            "fail" if reasons else "pass",
            "rpc " + ("; ".join(reasons) if reasons else f"healthy, Testnet passphrase, protocol {proto} >= {need}, ledger {seq}"),
            protocol_version=proto, latest_ledger=seq, required_protocol=need,
        )

    def _contract_protocol(self):
        set_id = (self.plan or {}).get("artifact_set")
        if not set_id:
            return None
        try:
            data = json.loads(self.probe.read_text(self.root / "infra" / "testnet" / "artifacts" / set_id / "artifact-set.json"))
            return int(data["protocol"])
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return None

    # contracts_built -------------------------------------------------------
    def load_plan(self):
        from .pipeline import plan_problems
        from .manifest import sha256_text

        try:
            raw = self.probe.read_text(self.deploy_plan_path)
            self.plan = json.loads(raw)
            self.plan_sha = sha256_text(raw)
        except (OSError, json.JSONDecodeError):
            self.add("plan.valid", "fail", "deploy plan missing or invalid JSON", level="configuration_validated")
            self.plan = None
            return
        problems = plan_problems(self.plan)
        if problems:
            self.add("plan.valid", "fail", "deploy plan invalid: " + "; ".join(problems[:5]),
                     level="configuration_validated", problems=problems)
        else:
            self.add("plan.valid", "pass", f"deploy plan structurally valid ({len(self.plan['steps'])} steps, "
                     "effects verified from argv)", level="configuration_validated")

    def _contracts(self) -> Dict[str, dict]:
        return (self.plan or {}).get("contracts", {}) or {}

    def check_deployable_crates(self):
        """Reproducibility source (rebuild): the declared packages must be cdylib
        crates of this workspace. The deployed bytes are the artifact set."""
        lvl = "configuration_validated"
        contracts = self._contracts()
        held = sorted({b for c in contracts.values() for b in c.get("blocked_by", [])})
        if held:
            self.add("artifacts.crates", "blocked", "contract crates not available in this worktree yet: blocked by "
                     + ", ".join(held), level=lvl, blocked_by=held)
            return
        packages = {r: c.get("package") for r, c in contracts.items()}
        undeclared = sorted(r for r, p in packages.items() if not p)
        code, out, _ = self.probe.run(
            ["cargo", "metadata", "--no-deps", "--format-version", "1", "--offline", "--locked"], cwd=self.root
        )
        if code != 0:
            self.add("artifacts.crates", "fail", "cargo metadata failed (offline, locked)", level=lvl)
            return
        try:
            meta = json.loads(out)
        except json.JSONDecodeError:
            self.add("artifacts.crates", "fail", "cargo metadata returned invalid JSON", level=lvl)
            return
        cdylib_packages = sorted({
            p["name"] for p in meta.get("packages", [])
            for t in p.get("targets", []) if "cdylib" in t.get("crate_types", [])
        })
        if undeclared:
            self.add("artifacts.crates", "blocked",
                     "contract packages not declared for: " + ", ".join(undeclared) + " (A-01); "
                     f"cdylib packages present: {', '.join(cdylib_packages) or 'none'}",
                     level=lvl, blocked_by=["A-01"], cdylib_packages=cdylib_packages)
            return
        missing = sorted(r for r, p in packages.items() if p not in cdylib_packages)
        dup = len(set(packages.values())) != len(packages)
        present = {p["name"] for p in meta.get("packages", [])}
        if missing and not dup and not (set(packages[r] for r in missing) & present):
            self.add("artifacts.crates", "blocked",
                     "contract sources not in this workspace (rebuild check needs the TASK-004 workspace: I-01)",
                     level=lvl, blocked_by=["I-01"], cdylib_packages=cdylib_packages)
            return
        if missing or dup:
            self.add("artifacts.crates", "fail",
                     ("declared packages without a cdylib target: " + ", ".join(f"{r}={packages[r]}" for r in missing) if missing else "")
                     + (" two roles share one package" if dup else ""), level=lvl)
        else:
            self.add("artifacts.crates", "pass", "one cdylib package per role: "
                     + ", ".join(f"{r}={p}" for r, p in sorted(packages.items())), level=lvl)

    def check_artifacts(self):
        lvl = "contracts_built"
        contracts = self._contracts()
        roles = sorted(contracts)
        if roles != sorted(REQUIRED_ROLES):
            self.add("artifacts.roles", "fail", f"plan must declare exactly the roles {sorted(REQUIRED_ROLES)} (got {roles})", level=lvl)
        else:
            self.add("artifacts.roles", "pass", "four distinct A9-H roles declared", level=lvl)
        held = sorted({b for r in roles for b in contracts[r].get("blocked_by", [])})
        if held:
            self.add("artifacts.files", "blocked", "artifacts declared but not integrated in this worktree: blocked by "
                     + ", ".join(held), level=lvl, blocked_by=held)
            return
        pending = [r for r in roles if not contracts[r].get("artifact")]
        if pending:
            self.add(
                "artifacts.files", "blocked", "artifact paths not yet declared for: " + ", ".join(pending), level=lvl,
                pending=pending, blocked_by=sorted({b for r in pending for b in contracts[r].get("blocked_by", [])} or {"A-01"}),
            )
            return
        problems, digests, paths = [], {}, {}
        for role in roles:
            rel = contracts[role]["artifact"]
            path = (self.root / rel)
            try:
                path.resolve().relative_to(self.root)
            except ValueError:
                problems.append(f"{role}: artifact path outside the repository")
                continue
            paths[role] = str(path.resolve())
            if not self.probe.exists(path):
                problems.append(f"{role}: declared artifact missing")
                continue
            data = self.probe.read_bytes(path)
            if len(data) < MIN_WASM_BYTES:
                problems.append(f"{role}: artifact empty or truncated ({len(data)} bytes)")
                continue
            if data[:4] != WASM_MAGIC or data[4:8] != WASM_VERSION_1:
                problems.append(f"{role}: not a WebAssembly v1 module")
                continue
            import hashlib

            from . import wasm as _wasm

            try:
                info = _wasm.inspect_contract(data)
            except Exception as exc:  # malformed module or spec
                problems.append(f"{role}: {exc}")
                continue
            ref = self._reference_abi(role)
            if ref is not None:
                diffs = _wasm.abi_differences(ref, _wasm.normalize_abi(info["spec"], self._abi_format()))
                if diffs:
                    problems.append(f"{role}: ABI differs from the {self.plan.get('artifact_set')} reference ({'; '.join(diffs[:2])})")
            elif self.plan.get("artifact_set"):
                problems.append(f"{role}: reference ABI missing for artifact set {self.plan.get('artifact_set')}")
            digests[role] = hashlib.sha256(data).hexdigest()
            want = contracts[role].get("expected") or {}
            if want.get("sha256") and want["sha256"] != digests[role]:
                problems.append(f"{role}: sha256 differs from the expected TASK-004 artifact")
            if want.get("size_bytes") is not None and want["size_bytes"] != len(data):
                problems.append(f"{role}: size differs from the expected TASK-004 artifact")
        if len(set(paths.values())) != len(paths):
            problems.append("two roles point at the same artifact file")
        if len(set(digests.values())) != len(digests):
            problems.append("two roles have byte-identical artifacts")
        blocked = sorted(r for r in roles if contracts[r].get("blocked_by"))
        if blocked:
            problems.append("contracts still blocked_by a dependency: " + ", ".join(blocked))
        set_id = (self.plan or {}).get("artifact_set")
        if set_id and not problems:
            from . import artifact_set as _aset

            try:
                tc = json.loads(self.probe.read_text(self.toolchain_path))
            except (OSError, json.JSONDecodeError):
                tc = None
            problems += [f"set {set_id}: {p}" for p in _aset.verify_set(self.root / "infra" / "testnet", set_id, tc)]
        if problems:
            self.add("artifacts.files", "fail", "; ".join(problems), level=lvl, problems=problems)
        else:
            self.add("artifacts.files", "pass", "four well-formed Soroban modules; expected hashes, full ABI, constructors, "
                     "protocol and toolchain metadata match" + (f" artifact set {set_id}" if set_id else ""),
                     level=lvl, sha256=digests)

    def _abi_format(self) -> int:
        set_id = (self.plan or {}).get("artifact_set")
        if not set_id:
            return 1
        try:
            data = json.loads(self.probe.read_text(self.root / "infra" / "testnet" / "artifacts" / set_id / "artifact-set.json"))
            return int(data.get("abi_format", 1))
        except (OSError, ValueError, json.JSONDecodeError):
            return 1

    def _reference_abi(self, role: str):
        set_id = (self.plan or {}).get("artifact_set")
        if not set_id:
            return None
        path = self.root / "infra" / "testnet" / "artifacts" / set_id / "abi" / f"{role}.json"
        try:
            return json.loads(self.probe.read_text(path))
        except (OSError, json.JSONDecodeError):
            return None

    # configuration_validated ----------------------------------------------
    def check_plan_completeness(self):
        lvl = "configuration_validated"
        if self.plan is None:
            return
        from .pipeline import plan_status

        st = plan_status(self.plan)
        if st["complete"]:
            self.add("plan.complete", "pass", "no blocked, incomplete or pending step; constructor ABI decided", level=lvl)
        else:
            self.add(
                "plan.complete", "blocked",
                f"{len(st['blocked_steps'])} blocked step(s), {len(st['incomplete_steps'])} incomplete command(s), "
                f"constructor ABI undecided for: {', '.join(st['undecided_constructor_abi']) or 'none'}; "
                f"blockers: {', '.join(st['blockers'])}",
                level=lvl, **st,
            )

    def check_toolchain_exact(self):
        drift = [c.id for c in self.checks if c.id.startswith(("tool.", "deps.")) and c.status not in ("pass", "info")]
        if drift:
            self.add("toolchain.exact", "fail", "toolchain or lockfile differs from the reference: " + ", ".join(drift),
                     level="configuration_validated")
        else:
            self.add("toolchain.exact", "pass", "toolchain and lockfile match the reference exactly", level="configuration_validated")

    # deployment_authorized ------------------------------------------------
    def check_authorization(self):
        lvl = "deployment_authorized"
        plan_open = bool((self.plan or {}).get("network_writes_allowed"))
        self.add("auth.plan_unlocked", "pass" if plan_open else "blocked",
                 "deploy plan " + ("allows" if plan_open else "does not allow (network_writes_allowed=false)") + " network writes",
                 level=lvl)
        env_open = bool(self.cfg and self.cfg.allow_network_writes)
        self.add("auth.process_unlock", "pass" if env_open else "blocked",
                 "MT7_ALLOW_NETWORK_WRITES=testnet " + ("present" if env_open else "absent") + " in the process environment",
                 level=lvl)
        reviewed = bool(self.cfg and self.cfg.rpc_reviewed)
        self.add("auth.rpc_reviewed", "pass" if reviewed else "fail",
                 "RPC host " + ("in" if reviewed else "NOT in") + " the committed allow-list", level=lvl)
        clean = self.git.get("dirty") is False
        self.add("auth.git_clean", "pass" if clean else "fail",
                 "working tree clean" if clean else "working tree dirty or unknown (D-09)", level=lvl)
        store = bool(self.cfg and self.probe.exists(self.cfg.stellar_config_dir))
        missing = []
        if store:
            try:
                ids = json.loads(self.probe.read_text(self.root / "infra" / "testnet" / "identities.json"))["identities"]
            except (OSError, KeyError, json.JSONDecodeError):
                ids = []
            missing = [i["alias"] for i in ids if not self.probe.exists(self.cfg.stellar_config_dir / "identity" / f"{i['alias']}.toml")]
            if not ids:
                missing = ["<identity plan unreadable>"]
        ok = store and not missing
        self.add("auth.identities_present", "pass" if ok else "blocked",
                 "every planned identity alias exists in the private store (files not read)" if ok
                 else ("private identity store absent (identities are created only when authorised)" if not store
                       else "identity aliases missing: " + ", ".join(missing)),
                 level=lvl, missing=missing)
        self.add("auth.execute_flag", "info", "--execute is still required per invocation; the pipeline re-checks every lock before each write",
                 level=lvl)

    # deployment_confirmed -------------------------------------------------
    def check_confirmation(self):
        lvl = "deployment_confirmed"
        if self.manifest_path is None:
            self.add("confirm.manifest", "skip", "no run evaluated (use --run-id)", level=lvl)
            self.add("demo.bootstrapped", "skip", "no run evaluated (use --run-id)", level="demonstration_ready")
            return
        from . import manifest as mf

        try:
            m = mf.load(self.manifest_path)
        except Exception as exc:
            self.add("confirm.manifest", "fail", str(exc), level=lvl)
            return
        problems = mf.validate(m, plan=self.plan, plan_sha256=self.plan_sha, cfg=self.cfg, strict=True,
                               repo_root=self.root, run_id=Path(self.manifest_path).parent.name) if self.plan else ["plan unavailable"]
        needed = [s["id"] for s in (self.plan or {}).get("steps", [])
                  if s.get("stage") in ("upload", "deploy", "verify_deployment")]
        status = {s["id"]: s["status"] for s in m.get("steps", [])}
        unfinished = [sid for sid in needed if status.get(sid) != "succeeded"]
        if problems or unfinished or not needed:
            self.add("confirm.manifest", "fail",
                     ("manifest inconsistent; " if problems else "") +
                     (f"{len(unfinished)} upload/deploy/verification step(s) not succeeded" if unfinished else ""),
                     level=lvl, problems=problems, unfinished=unfinished)
        else:
            self.add("confirm.manifest", "pass", "all upload, deploy and verification steps succeeded", level=lvl)
        boot = [s["id"] for s in (self.plan or {}).get("steps", []) if s.get("stage") in ("bootstrap", "check")]
        pending = [sid for sid in boot if status.get(sid) != "succeeded"]
        self.add("demo.bootstrapped", "pass" if boot and not pending else "fail",
                 "bootstrap and state checks succeeded (eligibility, mint, approve, issue, reads)" if boot and not pending
                 else f"{len(pending)} bootstrap/check step(s) not succeeded", level="demonstration_ready", pending=pending)

    # report ----------------------------------------------------------------
    def levels(self) -> Dict[str, dict]:
        out: Dict[str, dict] = {}

        def reasons_for(level, strict):
            bad = []
            for c in self.checks:
                if c.level != level:
                    continue
                if c.status == "fail" or (strict and c.status in ("blocked", "warn")):
                    bad.append(f"{c.id}: {c.status}")
                if strict and c.status == "skip" and level in ("deployment_confirmed", "demonstration_ready"):
                    bad.append(f"{c.id}: not evaluated")
            return bad

        infra = reasons_for("infrastructure_prepared", strict=False)
        out["infrastructure_prepared"] = {"ready": not infra, "reasons": infra}
        prev_ok = not infra
        prev_name = "infrastructure_prepared"
        for level in ("contracts_built", "configuration_validated", "deployment_authorized"):
            reasons = reasons_for(level, strict=True)
            if not prev_ok:
                reasons = [f"requires {prev_name}"] + reasons
            ready = prev_ok and not reasons
            out[level] = {"ready": ready, "reasons": reasons}
            prev_ok, prev_name = ready, level
        conf = reasons_for("deployment_confirmed", strict=True)
        if not out["configuration_validated"]["ready"]:
            conf = ["requires configuration_validated"] + conf
        out["deployment_confirmed"] = {"ready": not conf, "reasons": conf}
        demo = reasons_for("demonstration_ready", strict=True)
        if not out["deployment_confirmed"]["ready"]:
            demo = ["requires deployment_confirmed"] + demo
        out["demonstration_ready"] = {"ready": not demo, "reasons": demo}
        return out

    def report(self) -> dict:
        counts = {s: sum(1 for c in self.checks if c.status == s) for s in STATUSES}
        levels = self.levels()
        return {
            "schema_version": "mandate.testnet.preflight/v2",
            "producer": PRODUCER,
            "readiness": levels,
            "infrastructure_ready": levels["infrastructure_prepared"]["ready"],
            "counts": counts,
            "checks": [asdict(c) for c in self.checks],
        }


def format_report(report: dict) -> str:
    marks = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "blocked": "BLCK", "info": "INFO", "skip": "SKIP"}
    lines = [f"[{marks[c['status']]}] {c['id']}: {c['detail']}" for c in report["checks"]]
    lines.append("")
    for level in LEVELS:
        item = report["readiness"][level]
        why = "" if item["ready"] else "  <- " + "; ".join(item["reasons"][:4]) + (" ..." if len(item["reasons"]) > 4 else "")
        lines.append(f"{level:<24} {'yes' if item['ready'] else 'no '}{why}")
    lines.append(" ".join(f"{k}={v}" for k, v in report["counts"].items()))
    return "\n".join(lines)
