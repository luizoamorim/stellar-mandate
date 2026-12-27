"""Isolated Stellar CLI invocation and verifiable command classification.

Every call:
  * runs with a scrubbed environment: no STELLAR_*, SOROBAN_*, XDG_* or
    RUST_LOG from the caller; PATH/locale/TMPDIR are inherited and, for every
    command except `contract build`, HOME points at a dedicated private
    directory (<private>/cli-home) instead of the user's home;
  * receives --config-dir pointing at the private, out-of-repository dir;
  * receives explicit --rpc-url and --network-passphrase (never --network NAME,
    which would consult a named network in some config);
  * receives --no-cache for network commands so no envelopes are cached;
  * refuses source/sign arguments that are not mt7-prefixed aliases (so a
    secret key or seed phrase can never be passed on the command line).

Classification (R1, finding P0-02). The effect of a command is derived from
its argv, never trusted from the plan:
  local  no network access at all
  read   network access that cannot submit a transaction
  write  may submit a transaction (or call friendbot)
Unknown commands, and options whose effect is indeterminate, are refused.
`contract invoke` is `read` only with an explicit `--send=no` (simulation,
never signed or submitted); otherwise it is `write`.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from . import proc
from .config import NetworkConfig
from .errors import ConfigError

INHERITED_ENV = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "TERM", "USER", "LOGNAME")
SCRUBBED_PREFIXES = ("STELLAR_", "SOROBAN_", "XDG_", "RUST_LOG")
SOURCE_FLAGS = {"--source-account", "--source", "-s", "--sign-with-key"}
EFFECTS = ("local", "read", "write")

# (group, sub) -> effect. `None` means "decided by _effect_of".
COMMAND_EFFECTS: Dict[Tuple[str, str], Optional[str]] = {
    ("contract", "build"): "local",
    ("contract", "info"): None,  # local with --wasm, read with --wasm-hash/--id
    ("contract", "upload"): "write",
    ("contract", "install"): "write",
    ("contract", "deploy"): "write",
    ("contract", "extend"): "write",
    ("contract", "restore"): "write",
    ("contract", "invoke"): None,  # read only with --send=no
    ("contract", "fetch"): "read",
    ("contract", "read"): "read",
    ("keys", "public-key"): "local",
    ("keys", "address"): "local",
    ("keys", "ls"): "local",
    ("keys", "generate"): "local",  # creates a key in the private config dir (phase 2+)
    ("keys", "fund"): "write",  # friendbot
    ("tx", "simulate"): "read",
    ("tx", "fetch"): "read",
    ("tx", "send"): "write",
    ("ledger", "latest"): "read",
    ("events", ""): "read",
}
NETWORK_EFFECTS = ("read", "write")
CONFIG_COMMANDS = {"contract", "keys", "tx", "ledger", "network", "events"}
NO_CONFIG_COMMANDS = {("contract", "build")}  # accepts --config-dir but needs none
USER_HOME_COMMANDS = {("contract", "build")}  # cargo/rustup need the real HOME
FORBIDDEN = {
    ("keys", "secret"),  # would print a secret
    ("keys", "use"),  # mutates default identity
    ("network", "use"),  # mutates default network
    ("env",),  # prints environment, may include secrets
}
FORBIDDEN_FLAGS = {
    "--sign-with-lab": "opens an external signing service",
    "--send=yes": "forces submission; use the default send mode for declared writes",
    "--is-view": "deprecated; use --send=no",
    "--pull": "pulls a container image from the network",
    "--docker-host": "delegates the build to an external engine",
}
INJECTED_FLAGS = ("--network", "-n", "--config-dir", "--rpc-url", "--network-passphrase", "--rpc-header")


def scrubbed_env(base: Optional[Mapping[str, str]] = None, extra: Optional[Mapping[str, str]] = None,
                 home: Optional[str] = None) -> Dict[str, str]:
    base = os.environ if base is None else base
    env = {k: base[k] for k in INHERITED_ENV if k in base}
    if home is not None:
        env["HOME"] = home
    elif "HOME" in base:
        env["HOME"] = base["HOME"]
    env["STELLAR_NO_UPDATE_CHECK"] = "1"
    env["NO_COLOR"] = "1"
    if extra:
        env.update(extra)
    return env


def scrubbed_names(base: Optional[Mapping[str, str]] = None) -> List[str]:
    """Names (never values) of caller variables that the wrapper drops."""
    base = os.environ if base is None else base
    relevant = ("STELLAR_", "SOROBAN_")
    xdg = {"XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "RUST_LOG"}
    return sorted(k for k in base if k.startswith(relevant) or k in xdg)


def _options(args: Sequence[str]) -> List[str]:
    args = [str(a) for a in args]
    return args[: args.index("--")] if "--" in args else args


def _head(args: Sequence[str]) -> Tuple[str, str]:
    args = [str(a) for a in args]
    group = args[0] if args else ""
    sub = args[1] if len(args) > 1 and not args[1].startswith("-") else ""
    return group, sub


def _has_flag(options: Sequence[str], flag: str) -> bool:
    return any(o == flag or o.startswith(flag + "=") for o in options)


def _flag_value(options: Sequence[str], flag: str) -> Optional[str]:
    for i, o in enumerate(options):
        if o == flag:
            return options[i + 1] if i + 1 < len(options) else ""
        if o.startswith(flag + "="):
            return o.split("=", 1)[1]
    return None


def classify(args: Sequence[str]) -> str:
    """Effect of a CLI argv: 'local', 'read' or 'write'. Raises ConfigError
    when the command is unknown, forbidden or its effect is indeterminate."""
    args = [str(a) for a in args]
    if not args:
        raise ConfigError("empty stellar command")
    group, sub = _head(args)
    if (group, sub) in FORBIDDEN or (group,) in FORBIDDEN:
        raise ConfigError(f"stellar {group} {sub} is forbidden by mt7".strip())
    key = (group, sub) if (group, sub) in COMMAND_EFFECTS else (group, "")
    if key not in COMMAND_EFFECTS:
        raise ConfigError(f"stellar {group} {sub}: effect unknown to mt7; refusing indeterminate command".strip())
    options = _options(args)
    for flag, why in FORBIDDEN_FLAGS.items():
        if flag in options or (flag.startswith("--") and "=" not in flag and _has_flag(options, flag)):
            raise ConfigError(f"{flag} is refused: {why}")
    effect = COMMAND_EFFECTS[key]
    if key == ("contract", "info"):
        sources = [f for f in ("--wasm", "--wasm-hash", "--contract-id", "--id") if _has_flag(options, f)]
        if len(sources) != 1:
            raise ConfigError("stellar contract info needs exactly one of --wasm/--wasm-hash/--contract-id")
        effect = "local" if sources == ["--wasm"] else "read"
    elif key == ("contract", "invoke"):
        if _has_flag(options, "--build-only"):
            raise ConfigError("contract invoke --build-only is not supported by mt7 (unsigned envelopes are not tracked)")
        send = _flag_value(options, "--send")
        if send is None:
            effect = "write"
        elif send == "no":
            effect = "read"
        elif send == "default":
            effect = "write"
        else:
            raise ConfigError(f"contract invoke --send={send} is refused")
    elif effect == "write" and _has_flag(options, "--build-only"):
        raise ConfigError(f"stellar {group} {sub} --build-only is not supported by mt7")
    return effect


def completeness_problems(args: Sequence[str]) -> List[str]:
    """Structural completeness of commands whose meaning depends on arguments."""
    args = [str(a) for a in args]
    group, sub = _head(args)
    options = _options(args)
    problems = []
    if (group, sub) == ("contract", "invoke"):
        if not _has_flag(options, "--id"):
            problems.append("contract invoke without --id")
        tail = args[args.index("--") + 1:] if "--" in args else []
        if not tail or tail[0].startswith("-"):
            problems.append("contract invoke without a function name after --")
    if (group, sub) == ("contract", "deploy") and not (_has_flag(options, "--wasm-hash") or _has_flag(options, "--wasm")):
        problems.append("contract deploy without --wasm-hash")
    if (group, sub) in (("contract", "deploy"), ("contract", "upload"), ("contract", "invoke")) and not any(
        _has_flag(options, f) for f in ("--source-account", "--source", "-s")
    ):
        problems.append(f"contract {sub} without an explicit --source-account alias")
    return problems


def _validate_sources(args: Sequence[str], alias_prefix: str) -> None:
    alias_re = re.compile("^" + re.escape(alias_prefix) + r"[a-z0-9][a-z0-9-]{0,30}$")
    for i, arg in enumerate(args):
        if arg == "--":
            break
        flag, value = arg, None
        if "=" in arg and arg.startswith("--"):
            flag, value = arg.split("=", 1)
        if flag in SOURCE_FLAGS:
            if value is None:
                value = args[i + 1] if i + 1 < len(args) else ""
            if not alias_re.match(value):
                raise ConfigError(
                    f"{flag} must be an isolated identity alias ({alias_prefix}...), never a key or seed"
                )


class StellarCli:
    def __init__(self, cfg: NetworkConfig, binary: str = "stellar", base_env: Optional[Mapping[str, str]] = None):
        self.cfg = cfg
        self.binary = binary
        self.base_env = base_env

    def env(self, args: Sequence[str] = ()) -> Dict[str, str]:
        extra = {}
        if self.cfg.rpc_header:
            extra["STELLAR_RPC_HEADERS"] = self.cfg.rpc_header
        if _head(args) == ("contract", "build"):
            # Offline, locked build: fails instead of fetching crates (P1-03).
            extra["CARGO_NET_OFFLINE"] = "true"
        home = None if _head(args) in USER_HOME_COMMANDS else str(self.cfg.cli_home)
        return scrubbed_env(self.base_env, extra, home=home)

    def argv(self, args: Sequence[str]) -> List[str]:
        args = [str(a) for a in args]
        effect = classify(args)  # refuses forbidden / unknown / indeterminate
        head = _head(args)
        _validate_sources(args, self.cfg.identity_alias_prefix)
        options = _options(args)
        for flag in INJECTED_FLAGS:
            if _has_flag(options, flag):
                raise ConfigError(f"{flag} is injected by mt7 and must not be supplied by the plan")
        injected: List[str] = []
        if head[0] in CONFIG_COMMANDS and head not in NO_CONFIG_COMMANDS:
            injected += ["--config-dir", str(self.cfg.stellar_config_dir)]
        if effect in NETWORK_EFFECTS:
            injected += ["--rpc-url", self.cfg.rpc_url, "--network-passphrase", self.cfg.passphrase]
            if head != ("keys", "fund"):
                injected.append("--no-cache")
        if "--" in args:
            cut = args.index("--")
            return [self.binary] + args[:cut] + injected + args[cut:]
        return [self.binary] + args + injected

    def run(self, args: Sequence[str], *, cwd: Optional[Path] = None, timeout: int = proc.DEFAULT_TIMEOUT, check=True):
        argv = self.argv(args)
        if _head(args) not in USER_HOME_COMMANDS:
            from .config import ensure_private_dir

            ensure_private_dir(self.cfg.cli_home)
        return proc.run(argv, env=self.env(args), cwd=cwd or self.cfg.repo_root, timeout=timeout, check=check)

    @staticmethod
    def effect(args: Sequence[str]) -> str:
        return classify(args)
