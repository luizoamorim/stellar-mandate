"""Minimal read-only Stellar RPC client (JSON-RPC 2.0 over https, stdlib).

Only methods in READ_ONLY_METHODS can be called; sendTransaction and
simulateTransaction are intentionally absent. The optional provider header is
taken from MT7_RPC_HEADER and never logged.
"""

from __future__ import annotations

import json
import urllib.request

from .config import NetworkConfig
from .errors import ConfigError

READ_ONLY_METHODS = {"getHealth", "getNetwork", "getLatestLedger", "getVersionInfo", "getTransaction", "getLedgerEntries"}
USER_AGENT = "mt7-testnet-infra"


def call(cfg: NetworkConfig, method: str, params=None, timeout: int = 15) -> dict:
    if method not in READ_ONLY_METHODS:
        raise ConfigError(f"RPC method {method} is not in the read-only allow-list")
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    request = urllib.request.Request(
        cfg.rpc_url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        method="POST",
    )
    if cfg.rpc_header:
        name, _, value = cfg.rpc_header.partition(":")
        request.add_header(name.strip(), value.strip())
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (https enforced by config)
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise RuntimeError(f"RPC error for {method}: code {payload['error'].get('code')}")
    return payload.get("result", {})
