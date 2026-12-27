"""WASM artifact registration and verification (SHA-256).

The SHA-256 of the exact uploaded bytes is the on-chain Wasm hash, so the
registered digest is later compared with the hash returned by
`stellar contract upload` and with the bytes fetched back by contract ID.
Upload must therefore use `--optimize=false` (optimisation belongs to the
build step, before registration).
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Dict, List, Optional

from .errors import ArtifactError

WASM_MAGIC = b"\x00asm"
WASM_VERSION_1 = b"\x01\x00\x00\x00"
REGISTRY_SCHEMA = "mandate.testnet.artifacts/v1"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_wasm(path: Path, max_bytes: Optional[int] = None) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ArtifactError(f"artifact missing: {path.name}")
    head = path.read_bytes()[:8]
    if head[:4] != WASM_MAGIC:
        raise ArtifactError(f"artifact is not a WebAssembly module: {path.name}")
    if head[4:8] != WASM_VERSION_1:
        raise ArtifactError(f"unsupported WebAssembly version in {path.name}")
    size = path.stat().st_size
    info = {"sha256": sha256_file(path), "size_bytes": size, "wasm_version": 1, "warnings": []}
    if max_bytes and size > max_bytes:
        info["warnings"].append(f"size {size} exceeds advisory limit {max_bytes}")
    return info


def _rel(path: Path, root: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(root.resolve()))
    except ValueError:
        raise ArtifactError(f"artifact must live inside the repository: {Path(path).name}")


def register(artifacts: Dict[str, Path], repo_root: Path, max_bytes: Optional[int] = None) -> dict:
    if not artifacts:
        raise ArtifactError("no artifacts to register")
    entries = {}
    errors: List[str] = []
    for role in sorted(artifacts):
        try:
            info = inspect_wasm(artifacts[role], max_bytes)
            entries[role] = {"path": _rel(artifacts[role], repo_root), **info}
        except ArtifactError as exc:
            errors.append(f"{role}: {exc}")
    if errors:
        raise ArtifactError("artifact registration failed:\n  - " + "\n  - ".join(errors))
    digests = [e["sha256"] for e in entries.values()]
    if len(set(digests)) != len(digests):
        raise ArtifactError("two roles resolve to byte-identical WASM; check the build output mapping")
    return {"schema_version": REGISTRY_SCHEMA, "artifacts": entries}


def verify(registry: dict, repo_root: Path) -> List[str]:
    """Problems found re-hashing the registered files (empty list == ok)."""
    problems = []
    if registry.get("schema_version") != REGISTRY_SCHEMA:
        problems.append("artifact registry schema_version mismatch")
    for role, entry in sorted(registry.get("artifacts", {}).items()):
        path = Path(repo_root) / entry.get("path", "")
        if not path.is_file():
            problems.append(f"{role}: artifact missing ({entry.get('path')})")
            continue
        actual = sha256_file(path)
        if actual != entry.get("sha256"):
            problems.append(f"{role}: sha256 changed since registration ({entry.get('sha256', '')[:12]} -> {actual[:12]})")
    return problems
