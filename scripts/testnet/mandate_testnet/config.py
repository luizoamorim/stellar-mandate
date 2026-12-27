"""Public network configuration, private (out-of-repository) settings and validation.

Separation of concerns (R1, finding P0-03):
  * infra/testnet/network.testnet.json   -> public, committed, no credentials.
  * $HOME/.config/stellar-mandate/testnet -> private root, OUTSIDE every
                                             repository/worktree, mode 0700:
      stellar/    isolated Stellar CLI config dir (identities, phase 2+)
      env         optional MT7_* overrides, mode 0600 (RPC provider settings)
      state/      run manifests and sanitized logs
      cli-home/   dedicated HOME for Stellar CLI processes
Nothing sensitive is ever stored inside the repository, ignored or not.

Global Stellar CLI configuration (~/.config/stellar, STELLAR_* variables) is
never consulted: every CLI call receives --config-dir and explicit network
flags, and runs with a scrubbed environment (stellar_cli.py).

The write unlock (MT7_ALLOW_NETWORK_WRITES) is read from the process
environment only: a persistent file can never authorise a write by itself.
"""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Mapping, Optional
from urllib.parse import urlsplit

from .errors import ConfigError

TESTNET_PASSPHRASE = "Test SDF Network ; September 2015"
KNOWN_OTHER_PASSPHRASES = {
    "Public Global Stellar Network ; September 2015": "mainnet (pubnet)",
    "Test SDF Future Network ; October 2022": "futurenet",
    "Standalone Network ; February 2017": "local standalone",
}
NETWORK_SCHEMA = "mandate.testnet.network/v1"
REQUIRED_KEYS = (
    "schema_version",
    "name",
    "network_passphrase",
    "rpc_url",
    "allowed_rpc_hosts",
    "friendbot_url",
    "explorer",
    "private_dir",
    "private_layout",
    "identity_alias_prefix",
)
EXPLORER_KEYS = ("tx", "contract", "account")
PRIVATE_LAYOUT_KEYS = ("stellar_config_dir", "env_file", "state_dir", "cli_home")
# Keys accepted in the private env file. MT7_ALLOW_NETWORK_WRITES and
# MT7_PRIVATE_DIR are deliberately absent: they come from the process only.
FILE_KEYS = {
    "MT7_RPC_URL",  # alternative RPC endpoint (https + allow-listed)
    "MT7_RPC_EXTRA_ALLOWED_HOSTS",  # unreviewed extra hosts: block writes/evidence
    "MT7_RPC_HEADER",  # secret, e.g. "X-API-Key: ..."; passed via env only
}
PROCESS_ONLY_KEYS = {"MT7_ALLOW_NETWORK_WRITES", "MT7_PRIVATE_DIR"}
ALLOWED_LOCAL_KEYS = FILE_KEYS | PROCESS_ONLY_KEYS
SECRET_LOCAL_KEYS = {"MT7_RPC_HEADER"}
ALIAS_PREFIX_RE = re.compile(r"^[a-z][a-z0-9]{1,8}-$")
# Legacy in-repository locations from phase 1. Their presence is a failure.
LEGACY_IN_REPO = ("infra/testnet/.stellar", "infra/testnet/.env.testnet")


def repo_root_from_here() -> Path:
    return Path(__file__).resolve().parents[3]


@dataclass
class NetworkConfig:
    name: str
    passphrase: str
    rpc_url: str
    allowed_rpc_hosts: List[str]
    committed_rpc_hosts: List[str]
    friendbot_url: str
    explorer: Dict[str, str]
    private_dir: Path
    stellar_config_dir: Path
    env_file: Path
    state_dir: Path
    cli_home: Path
    identity_alias_prefix: str
    repo_root: Path
    max_wasm_bytes: Optional[int] = None
    rpc_header: Optional[str] = field(default=None, repr=False)  # secret
    allow_network_writes: bool = False
    source_files: List[str] = field(default_factory=list)

    @property
    def rpc_host(self) -> str:
        return urlsplit(self.rpc_url).hostname or ""

    @property
    def rpc_reviewed(self) -> bool:
        """True only when the RPC host is in the committed (reviewed) allow-list."""
        return self.rpc_host in self.committed_rpc_hosts

    def public_view(self) -> dict:
        """Safe to print or embed in manifests/evidence (no private paths)."""
        return {
            "name": self.name,
            "network_passphrase": self.passphrase,
            "rpc_url": self.rpc_url,
            "rpc_host": self.rpc_host,
            "rpc_reviewed": self.rpc_reviewed,
            "rpc_header_configured": self.rpc_header is not None,
            "friendbot_url": self.friendbot_url,
            "explorer": dict(self.explorer),
            "private_dir": "<private>",
            "identity_alias_prefix": self.identity_alias_prefix,
            "allow_network_writes": self.allow_network_writes,
        }


def _inside(child: Path, root: Path) -> bool:
    try:
        Path(child).resolve().relative_to(Path(root).resolve())
        return True
    except ValueError:
        return False


def expand_home(raw: str, environ: Mapping[str, str]) -> Path:
    home = environ.get("HOME")
    if raw == "~" or raw.startswith("~/"):
        if not home:
            raise ConfigError("HOME is not set; cannot locate the private directory")
        return Path(home) / raw[2:]
    if raw.startswith("$HOME/"):
        if not home:
            raise ConfigError("HOME is not set; cannot locate the private directory")
        return Path(home) / raw[len("$HOME/"):]
    return Path(raw)


def global_stellar_dirs(environ: Mapping[str, str]) -> List[Path]:
    home = Path(environ.get("HOME") or "/nonexistent-home")
    dirs = [home / ".config" / "stellar", home / ".config" / "soroban", home / ".stellar", home / ".soroban",
            home / ".local" / "share" / "stellar"]
    xdg = environ.get("XDG_CONFIG_HOME")
    if xdg:
        dirs.append(Path(xdg) / "stellar")
    return dirs


def _git_worktree_of(path: Path) -> Optional[Path]:
    """Nearest ancestor (or self) holding a .git entry, if any."""
    for candidate in [path, *path.parents]:
        if (candidate / ".git").exists():
            return candidate
    return None


def private_dir_problems(private_dir: Path, repo_root: Path, environ: Mapping[str, str]) -> List[str]:
    """Location rules; independent of whether the directory exists yet."""
    problems: List[str] = []
    if not private_dir.is_absolute():
        return ["private_dir must be an absolute path (use ~/... or $HOME/...)"]
    real = private_dir.resolve()  # resolves symlinks of existing components
    root = repo_root.resolve()
    if _inside(real, root) or _inside(root, real):
        problems.append("private_dir must be outside the repository (and must not contain it)")
    worktree = _git_worktree_of(real)
    if worktree is not None:
        problems.append("private_dir must not be inside a git working tree")
    for g in global_stellar_dirs(environ):
        if _inside(real, g) or _inside(g, real):
            problems.append("private_dir must not overlap the global Stellar CLI configuration")
            break
    return problems


def permission_problems(path: Path, *, kind: str) -> List[str]:
    """Owner and mode checks for an existing private path ("dir" or "file")."""
    problems: List[str] = []
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return problems
    label = path.name or str(path)
    if stat.S_ISLNK(st.st_mode):
        return [f"{label}: must not be a symbolic link"]
    if kind == "dir" and not stat.S_ISDIR(st.st_mode):
        return [f"{label}: must be a directory"]
    if kind == "file" and not stat.S_ISREG(st.st_mode):
        return [f"{label}: must be a regular file"]
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        problems.append(f"{label}: must be owned by the current user")
    if st.st_mode & 0o077:
        want = "0700" if kind == "dir" else "0600"
        problems.append(f"{label}: permissions too open (mode {oct(st.st_mode & 0o777)}, required {want})")
    return problems


def parse_env_file(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            raise ConfigError(f"{path.name}:{number}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key in PROCESS_ONLY_KEYS:
            raise ConfigError(
                f"{path.name}:{number}: {key} is accepted from the process environment only; "
                "a persistent file must never unlock writes or relocate the private directory"
            )
        if key not in FILE_KEYS:
            # Refuse STELLAR_* or any other key so that credentials can never be
            # smuggled into the CLI environment through this file.
            raise ConfigError(f"{path.name}:{number}: key {key!r} is not an allowed MT7_* setting")
        values[key] = value
    return values


def validate_https_url(url: str, what: str, problems: List[str], allowed_hosts=None) -> None:
    try:
        parts = urlsplit(url)
    except ValueError:
        problems.append(f"{what}: unparseable URL")
        return
    if parts.scheme != "https":
        problems.append(f"{what}: must use https")
    if parts.username or parts.password or "@" in parts.netloc:
        problems.append(f"{what}: must not embed credentials (user-info)")
    if parts.query or parts.fragment:
        problems.append(f"{what}: must not carry a query string or fragment (credentials belong in MT7_RPC_HEADER)")
    if not parts.hostname:
        problems.append(f"{what}: missing host")
    elif allowed_hosts is not None and parts.hostname not in allowed_hosts:
        problems.append(f"{what}: host {parts.hostname!r} is not in the allow-list")


def load_network_config(
    path: Path,
    repo_root: Optional[Path] = None,
    environ: Optional[Mapping[str, str]] = None,
    private_dir: Optional[Path] = None,
) -> NetworkConfig:
    """Load and validate. Raises ConfigError listing every problem found.

    The private directory is located (in order) by the explicit argument,
    MT7_PRIVATE_DIR in the process environment, or network.testnet.json.
    It does not need to exist; when it exists its permissions are enforced.
    """
    repo_root = (repo_root or repo_root_from_here()).resolve()
    environ = os.environ if environ is None else environ
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"network config not found: {Path(path).name}")
    except json.JSONDecodeError as exc:
        raise ConfigError(f"network config is not valid JSON: {exc}")
    if not isinstance(data, dict):
        raise ConfigError("network config must be a JSON object")

    problems: List[str] = []
    missing = [k for k in REQUIRED_KEYS if data.get(k) in (None, "", [], {})]
    if missing:
        raise ConfigError("incomplete network config, missing: " + ", ".join(missing))
    if data["schema_version"] != NETWORK_SCHEMA:
        problems.append(f"schema_version must be {NETWORK_SCHEMA}")
    for legacy in ("stellar_config_dir", "state_dir"):
        if legacy in data:
            problems.append(f"{legacy} is no longer accepted in the public config (private state lives outside the repository)")

    # private directory ------------------------------------------------------
    raw_private = str(private_dir) if private_dir is not None else (environ.get("MT7_PRIVATE_DIR") or data["private_dir"])
    try:
        pdir = expand_home(raw_private, environ)
    except ConfigError as exc:
        raise ConfigError(str(exc))
    problems += private_dir_problems(pdir, repo_root, environ)
    layout = data["private_layout"] if isinstance(data["private_layout"], dict) else {}
    for key in PRIVATE_LAYOUT_KEYS:
        value = layout.get(key)
        if not value or "/" in value or value.startswith("."):
            problems.append(f"private_layout.{key} must be a simple sub-directory/file name")
    if problems:
        raise ConfigError("invalid network config:\n  - " + "\n  - ".join(problems))
    pdir = pdir.resolve()
    sub = {k: pdir / layout[k] for k in PRIVATE_LAYOUT_KEYS}
    for key in ("stellar_config_dir", "state_dir", "cli_home"):
        problems += [f"private {key}: {p}" for p in permission_problems(sub[key], kind="dir")]
    problems += [f"private dir: {p}" for p in permission_problems(pdir, kind="dir")]
    problems += [f"private env file: {p}" for p in permission_problems(sub["env_file"], kind="file")]

    local: Dict[str, str] = {}
    sources = [Path(path).name]
    if not problems and sub["env_file"].is_file():
        local.update(parse_env_file(sub["env_file"]))
        sources.append("<private>/" + layout["env_file"])
    for key in FILE_KEYS:  # process environment wins over the file
        if environ.get(key):
            local[key] = environ[key]

    # network identity ---------------------------------------------------------
    if data["name"] != "testnet":
        problems.append(f"name must be 'testnet' (got {data['name']!r})")
    passphrase = data["network_passphrase"]
    if passphrase in KNOWN_OTHER_PASSPHRASES:
        problems.append(
            f"network_passphrase belongs to {KNOWN_OTHER_PASSPHRASES[passphrase]}; only Testnet is permitted"
        )
    elif passphrase != TESTNET_PASSPHRASE:
        problems.append("network_passphrase does not match the Stellar Testnet passphrase")

    committed_hosts = list(data["allowed_rpc_hosts"])
    allowed_hosts = list(committed_hosts)
    extra = local.get("MT7_RPC_EXTRA_ALLOWED_HOSTS", "")
    allowed_hosts += [h.strip() for h in extra.split(",") if h.strip()]
    rpc_url = local.get("MT7_RPC_URL") or data["rpc_url"]
    validate_https_url(rpc_url, "rpc_url", problems, allowed_hosts)
    validate_https_url(data["friendbot_url"], "friendbot_url", problems, ["friendbot.stellar.org"])

    explorer = data["explorer"]
    if not isinstance(explorer, dict):
        problems.append("explorer must be an object")
        explorer = {}
    allowed_explorer_hosts = data.get("allowed_explorer_hosts", ["stellar.expert"])
    for key in EXPLORER_KEYS:
        template = explorer.get(key)
        if not template:
            problems.append(f"explorer.{key} missing")
            continue
        placeholder = "{hash}" if key == "tx" else "{id}"
        if placeholder not in template:
            problems.append(f"explorer.{key} must contain {placeholder}")
        if "/testnet/" not in template:
            problems.append(f"explorer.{key} must point at a testnet explorer path")
        validate_https_url(template.replace(placeholder, "x"), f"explorer.{key}", problems, allowed_explorer_hosts)

    prefix = data["identity_alias_prefix"]
    if not ALIAS_PREFIX_RE.match(prefix):
        problems.append("identity_alias_prefix must look like 'mt7-'")

    allow_writes_raw = environ.get("MT7_ALLOW_NETWORK_WRITES", "")
    if allow_writes_raw not in ("", "testnet"):
        problems.append("MT7_ALLOW_NETWORK_WRITES must be unset or exactly 'testnet'")

    if problems:
        raise ConfigError("invalid network config:\n  - " + "\n  - ".join(problems))

    max_wasm = data.get("max_wasm_bytes")
    return NetworkConfig(
        name=data["name"],
        passphrase=passphrase,
        rpc_url=rpc_url,
        allowed_rpc_hosts=allowed_hosts,
        committed_rpc_hosts=committed_hosts,
        friendbot_url=data["friendbot_url"],
        explorer=dict(explorer),
        private_dir=pdir,
        stellar_config_dir=sub["stellar_config_dir"],
        env_file=sub["env_file"],
        state_dir=sub["state_dir"],
        cli_home=sub["cli_home"],
        identity_alias_prefix=prefix,
        repo_root=repo_root,
        max_wasm_bytes=int(max_wasm) if max_wasm else None,
        rpc_header=local.get("MT7_RPC_HEADER") or None,
        allow_network_writes=allow_writes_raw == "testnet",
        source_files=sources,
    )


def ensure_private_dir(path: Path) -> Path:
    """Create a private directory (and missing parents) with mode 0700, then
    verify it. Used only when a command actually needs to write state."""
    path = Path(path)
    missing = []
    probe = path
    while not probe.exists():
        missing.append(probe)
        probe = probe.parent
    for p in reversed(missing):
        p.mkdir(mode=0o700)
        os.chmod(p, 0o700)
    problems = permission_problems(path, kind="dir")
    if problems:
        raise ConfigError("private directory unusable:\n  - " + "\n  - ".join(problems))
    return path


def state_dir_problems(state_dir: Path, repo_root: Path) -> List[str]:
    """An explicit --state-dir must also stay outside the repository."""
    if _inside(state_dir, repo_root) or _inside(repo_root, state_dir):
        return ["state directory must be outside the repository"]
    return []


def default_paths(repo_root: Optional[Path] = None) -> Dict[str, Path]:
    root = (repo_root or repo_root_from_here()).resolve()
    infra = root / "infra" / "testnet"
    return {
        "repo_root": root,
        "infra": infra,
        "network": infra / "network.testnet.json",
        "toolchain": infra / "toolchain.json",
        "identities": infra / "identities.json",
        "deploy_plan": infra / "deploy-plan.json",
        "scenarios": infra / "scenarios.v1.json",
        "schema_dir": infra / "schema",
    }
