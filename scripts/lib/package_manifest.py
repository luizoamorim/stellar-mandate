"""Writes manifest.json of a Mandate interface package (deterministic: no
timestamps, no run paths). Usage:

  python3 -I scripts/lib/package_manifest.py <package-dir> <version> <task> <status> <versions.txt> <sources.sha256>

The package directory must already contain wasm/, spec/ and abi/.
"""
import hashlib
import json
import os
import sys

CONTRACTS = [
    ("MandateGate", "mandate_gate", "__constructor(cfg: Config)"),
    ("Executor", "executor", "__constructor(gate: Address)"),
    ("RwaToken", "rwa_token", "__constructor(issuer: Address, compliance: Address, identity: Address, decimals: u32, name: String, symbol: String)"),
    ("DemoIdentity", "demo_identity", "__constructor(admin: Address)"),
]
SALTS = {
    "identity": ("mandate:testnet:v1:identity", "378959a775ac0e32333ee7fc4df5edbc8dbcebb9126440fd2a4693aa918d3532"),
    "gate": ("mandate:testnet:v1:gate", "7914230f3c2238227dfcedd783cbf4b9218c9513418cfe126e6317ce2aca338d"),
    "executor": ("mandate:testnet:v1:executor", "daeb27fadbf06a6bdce04a92b381f42fc10629e64db55df648f326b214a48c91"),
    "rwa-token": ("mandate:testnet:v1:rwa-token", "54765086577ea064cd73e8b5e297004533a9a28efb61135bbd95433bbd12bbd5"),
}


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def main():
    pkg, version, task, status, versions_path, sources_path = sys.argv[1:7]
    versions = {}
    with open(versions_path) as f:
        for line in f:
            if "=" in line:
                k, v = line.rstrip("\n").split("=", 1)
                versions[k] = v
    sources = []
    with open(sources_path) as f:
        for line in f:
            h, p = line.rstrip("\n").split("  ", 1)
            if p.startswith(("contracts/", "crates/")) or p in ("Cargo.toml", "Cargo.lock", "rust-toolchain.toml"):
                sources.append({"path": p, "sha256": h})
    for label, salt in SALTS.values():
        assert hashlib.sha256(label.encode()).hexdigest() == salt, label
    contracts = []
    for name, stem, ctor in CONTRACTS:
        wasm = os.path.join(pkg, "wasm", stem + ".wasm")
        abi_path = os.path.join(pkg, "abi", stem + ".abi")
        with open(abi_path) as f:
            abi = [l.rstrip("\n") for l in f if l.strip()]
        with open(os.path.join(pkg, "spec", stem + ".json")) as f:
            spec = json.load(f)
        contracts.append({
            "name": name,
            "wasm": {"path": f"wasm/{stem}.wasm", "sha256": sha(wasm), "bytes": os.path.getsize(wasm)},
            "spec_json": {"path": f"spec/{stem}.json", "sha256": sha(os.path.join(pkg, "spec", stem + ".json")), "entries": len(spec)},
            "client_rs": {"path": f"spec/{stem}.rs", "sha256": sha(os.path.join(pkg, "spec", stem + ".rs"))},
            "abi": {"path": f"abi/{stem}.abi", "sha256": sha(abi_path), "entries": len(abi)},
            "constructor": ctor,
            "functions": [l[3:] for l in abi if l.startswith("fn ")],
            "errors": [l[6:] for l in abi if l.startswith("error ")],
            "events": [l[6:] for l in abi if l.startswith("event ")],
            "types": [l for l in abi if l.startswith(("struct ", "union ", "enum "))],
        })
    manifest = {
        "schema": "mandate-interface-package/1",
        "package": "mandate-interfaces",
        "version": version,
        "task": task,
        "status": status,
        "network_validated": False,
        "toolchain": {
            "rustc": versions.get("rustc"),
            "stellar_cli": versions.get("stellar_cli"),
            "soroban_sdk": versions.get("soroban-sdk"),
            "soroban_env_host": versions.get("soroban-env-host"),
            "stellar_tokens": versions.get("stellar-tokens"),
            "target": "wasm32v1-none",
            "build": "stellar contract build --locked (optimize default)",
            "cargo_lock_sha256": versions.get("cargo_lock_sha256"),
        },
        "contract_sources": sources,
        "deployment": {
            "order": ["DemoIdentity", "MandateGate", "Executor", "RwaToken"],
            "address": "SHA-256(XDR(HashIdPreimage::ContractId{network_id, ContractIdPreimage::Address{deployer, salt}}))",
            "salt": "SHA-256(UTF-8 label)",
            "salts": {k: {"label": l, "hex": h} for k, (l, h) in SALTS.items()},
            "gate_config": "Config{issuer, token: predicted token, executor: predicted executor}; six role inequalities (InvalidConfig #18)",
            "executor_requires": "Gate deployed first; Gate.config().executor == self (WrongWiring #902)",
        },
        "contracts": contracts,
    }
    with open(os.path.join(pkg, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
