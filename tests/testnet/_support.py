"""Shared helpers for the offline TASK-007 tests. No network, no keys.

Every external command is a fake executable inside a temporary directory;
the real `stellar` binary is never invoked by the pipeline tests.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
INFRA = REPO / "infra" / "testnet"
SCRIPTS = REPO / "scripts" / "testnet"
sys.path.insert(0, str(SCRIPTS))

from mandate_testnet import strkey  # noqa: E402
import urllib.request  # noqa: E402


def _network_disabled(*args, **kwargs):
    raise RuntimeError("network access is disabled in the offline test suite")


# Hard guarantee: no test can reach an RPC endpoint, whatever the code path.
urllib.request.urlopen = _network_disabled

GIT = {"commit": "0123456789abcdef0123456789abcdef01234567", "dirty": False}
# Public-only test values. The zero account has no usable secret.
ZERO_ACCOUNT = "GAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAWHF"
FAKE_CONTRACT = strkey.encode("contract", bytes([7]) * 32)
FAKE_CONTRACT_2 = strkey.encode("contract", bytes([8]) * 32)
# Shaped like a secret seed so the sanitizer must catch it; not a real key.
FAKE_SEED_SHAPE = "S" + "A" * 55
WASM_BYTES = b"\x00asm\x01\x00\x00\x00" + b"\x00" * 120

FAKE_STELLAR = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "behavior.json")) as fh:
    beh = json.load(fh)
argv = sys.argv[1:]
with open(os.path.join(here, "calls.jsonl"), "a") as fh:
    fh.write(json.dumps({"argv": argv, "env": dict(os.environ)}) + "\n")
cmd = " ".join(argv[:2])
fail = beh.get("fail", {}).get(cmd)
if fail:
    sys.stderr.write(fail.get("stderr", "") + "\n")
    sys.exit(fail["code"])
def opt(name):
    return argv[argv.index(name) + 1] if name in argv else None
TX = beh.get("tx_hashes", {"contract upload": "cd" * 32, "contract deploy": "ab" * 32, "contract invoke": "ef" * 32})
if cmd == "contract upload":
    sys.stderr.write("Transaction hash is " + TX["contract upload"] + "\n")
    with open(opt("--wasm"), "rb") as fh:
        print(beh.get("upload_hash") or hashlib.sha256(fh.read()).hexdigest())
elif cmd == "contract deploy":
    sys.stderr.write("Transaction hash is " + TX["contract deploy"] + "\n")
    print(beh["contract_id"])
elif cmd == "contract fetch":
    with open(beh["fetch_source"], "rb") as src, open(opt("--out-file"), "wb") as dst:
        dst.write(beh.get("fetch_bytes", "").encode() or src.read())
elif cmd == "keys public-key":
    print(beh["address"])
elif cmd == "contract info":
    sys.stderr.write("\u2139\ufe0f  Loading contract spec from file...\n")  # stderr, as the real CLI 28.1.0
    by_file = beh.get("interface_by_file", {})
    name = os.path.basename(opt("--wasm") or "")
    print(json.dumps(by_file[name] if name in by_file else
                     beh.get("interface", [{"function_v0": {"name": "__constructor", "inputs": [{"name": "gate"}]}}])))
elif cmd == "contract invoke":
    if beh.get("invoke_stderr"):
        sys.stderr.write(beh["invoke_stderr"] + "\n")
    print(beh.get("invoke_stdout", "ok"))
else:
    print("ok")
'''


class TempRepo(unittest.TestCase):
    """A throw-away repository root with a copy of the public network config and
    a throw-away private directory OUTSIDE it (never the user's real one)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mt7-test-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "repo"
        (self.root / "infra" / "testnet").mkdir(parents=True)
        shutil.copy(INFRA / "network.testnet.json", self.root / "infra" / "testnet" / "network.testnet.json")
        self.network_path = self.root / "infra" / "testnet" / "network.testnet.json"
        self.home = self.tmp / "home"
        self.home.mkdir(mode=0o700)
        self.private = self.tmp / "private"  # created on demand by tests / the pipeline
        self.bin = self.tmp / "bin"
        self.bin.mkdir()

    def network_json(self):
        return json.loads(self.network_path.read_text())

    def write_network(self, data):
        self.network_path.write_text(json.dumps(data))

    def make_private(self, mode=0o700, env_text=None, env_mode=0o600):
        self.private.mkdir(mode=mode, exist_ok=True)
        os.chmod(self.private, mode)
        if env_text is not None:
            env = self.private / "env"
            env.write_text(env_text)
            os.chmod(env, env_mode)
        return self.private

    def cfg(self, environ=None, private_dir=None):
        from mandate_testnet.config import load_network_config

        return load_network_config(self.network_path, self.root, environ=environ or {"HOME": str(self.home)},
                                   private_dir=private_dir or self.private)

    def fake_stellar(self, behavior):
        path = self.bin / "stellar"
        path.write_text(FAKE_STELLAR)
        path.chmod(0o755)
        (self.bin / "behavior.json").write_text(json.dumps(behavior))
        return str(path)

    def calls(self):
        log = self.bin / "calls.jsonl"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def wasm(self, name="gate.wasm", data=WASM_BYTES):
        path = self.root / "build" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2))
    return Path(path)


def unsetenv(*names):
    for name in names:
        os.environ.pop(name, None)
