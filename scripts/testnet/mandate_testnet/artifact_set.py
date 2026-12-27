"""Versioned artifact sets: the single canonical origin of deployable bytes.

    infra/testnet/artifacts/<set-id>/
        artifact-set.json     schema mandate.testnet.artifact-set/v1
        <role>.wasm           the exact bytes (one file per role)
        abi/<role>.json       normalised ABI extracted from those bytes

Two import paths, both refusing anything not matching what was published:

  import_set       a directory of WASM + an `artifacts.txt`-style list
                   (task-004);
  import_package   the official interface package format
                   (`mandate-interface-package/1`: SHA256SUMS + manifest.json
                   + wasm/ + spec/), pinned by the SHA-256 of SHA256SUMS
                   (task-005 / package v2). The source package is only read.

The reference ABI is always extracted from the verified bytes (wasm.py).
`abi_format` is recorded per set: task-004 keeps format 1 (its committed files
are preserved byte for byte); new sets use format 2, which compares events
fully. `verify_set` repeats every check from scratch.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Dict, List, Optional

from . import wasm
from .errors import ArtifactError

SET_SCHEMA = "mandate.testnet.artifact-set/v1"
PACKAGE_SCHEMA = "mandate-interface-package/1"
SET_ID_RE = re.compile(r"^task-[0-9]{3}(-[a-z0-9]+)?$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
EXPECTED_LINE_RE = re.compile(r"^([0-9a-f]{64})\s+(\S+\.wasm)(?:\s+([0-9]+)\s+bytes)?\s*$")
SUMS_LINE_RE = re.compile(r"^([0-9a-f]{64})  (\S+)$")
ROLE_FILES = {
    "demo_identity": "demo_identity.wasm",
    "mandate_gate": "mandate_gate.wasm",
    "executor": "executor.wasm",
    "rwa_token": "rwa_token.wasm",
}
PACKAGES = {"demo_identity": "demo-identity", "mandate_gate": "mandate-gate", "executor": "executor", "rwa_token": "rwa-token"}
SALT_COMPONENTS = {"demo_identity": "identity", "mandate_gate": "gate", "executor": "executor", "rwa_token": "rwa-token"}


def set_dir(infra: Path, set_id: str) -> Path:
    if not SET_ID_RE.match(set_id):
        raise ArtifactError("artifact set id must look like task-004 or task-005-r1")
    return Path(infra) / "artifacts" / set_id


def canonical(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True) + "\n"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now(now: Optional[str]) -> str:
    return now or _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_expected_list(text: str) -> Dict[str, dict]:
    """`<sha256>  <file>  <size> bytes` per line (TASK-004 artifacts.txt)."""
    out = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        m = EXPECTED_LINE_RE.match(line.strip())
        if not m:
            raise ArtifactError(f"unrecognised expected-hash line: {line.strip()[:60]}")
        out[m.group(2)] = {"sha256": m.group(1), "size_bytes": int(m.group(3)) if m.group(3) else None}
    return out


def parse_sums(text: str) -> Dict[str, str]:
    """`<sha256>  <relative path>` per line (sha256sum format, two spaces)."""
    out: Dict[str, str] = {}
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        m = SUMS_LINE_RE.match(line)
        if not m or m.group(2).startswith("/") or ".." in Path(m.group(2)).parts:
            raise ArtifactError(f"SHA256SUMS line {n} is not `<sha256>  <relative path>`")
        if m.group(2) in out:
            raise ArtifactError(f"SHA256SUMS lists {m.group(2)} twice")
        out[m.group(2)] = m.group(1)
    if not out:
        raise ArtifactError("SHA256SUMS is empty")
    return out


def _inspect(role: str, data: bytes, abi_format: int) -> dict:
    info = wasm.inspect_contract(data)
    abi = wasm.normalize_abi(info["spec"], abi_format)
    if "__constructor" not in abi["functions"]:
        raise ArtifactError(f"{role}: contract has no __constructor")
    return {"abi": abi, "env_meta": info["env_meta"], "meta": info["meta"]}


def _entry(role: str, data: bytes, inspected: dict) -> dict:
    return {
        "file": ROLE_FILES[role],
        "package": PACKAGES[role],
        "sha256": sha256(data),
        "size_bytes": len(data),
        "abi": f"abi/{role}.json",
        "abi_sha256": sha256(canonical(inspected["abi"]).encode()),
        "constructor": inspected["abi"]["functions"]["__constructor"]["inputs"],
        "protocol": inspected["env_meta"].get("protocol"),
        "meta": inspected["meta"],
    }


def _write_set(set_id: str, infra: Path, staged: Dict[str, tuple], manifest_extra: dict) -> dict:
    entries = {role: _entry(role, data, inspected) for role, (data, inspected) in staged.items()}
    shas = [e["sha256"] for e in entries.values()]
    if len(set(shas)) != len(shas):
        raise ArtifactError("two roles have identical bytes")
    dest = set_dir(infra, set_id)
    if dest.exists():
        shutil.rmtree(dest)
    (dest / "abi").mkdir(parents=True)
    for role, (data, inspected) in staged.items():
        (dest / ROLE_FILES[role]).write_bytes(data)
        (dest / "abi" / f"{role}.json").write_text(canonical(inspected["abi"]), encoding="utf-8")
    manifest = {"schema_version": SET_SCHEMA, "id": set_id, **manifest_extra,
                "protocol": max(e["protocol"] or 0 for e in entries.values()), "artifacts": entries}
    (dest / "artifact-set.json").write_text(canonical(manifest), encoding="utf-8")
    return manifest


def import_set(set_id: str, source: Path, expected_list: Path, infra: Path, source_ref: Dict[str, str],
               status: str = "candidate", now: Optional[str] = None, abi_format: int = 2) -> dict:
    source = Path(source)
    expected = parse_expected_list(Path(expected_list).read_text(encoding="utf-8"))
    problems, staged = [], {}
    for role, name in ROLE_FILES.items():
        path = source / name
        if name not in expected:
            problems.append(f"{role}: {name} absent from the expected list")
            continue
        if not path.is_file():
            problems.append(f"{role}: {name} missing in the source directory")
            continue
        data = path.read_bytes()
        want = expected[name]
        if sha256(data) != want["sha256"] or (want["size_bytes"] is not None and len(data) != want["size_bytes"]):
            problems.append(f"{role}: {name} does not match the expected sha256/size")
            continue
        try:
            staged[role] = (data, _inspect(role, data, abi_format))
        except ArtifactError as exc:
            problems.append(f"{role}: {exc}")
    if problems:
        raise ArtifactError("artifact set import refused:\n  - " + "\n  - ".join(problems))
    extra = {"status": status, "imported_at": _now(now), "source": dict(source_ref)}
    if abi_format != 1:
        extra["abi_format"] = abi_format
    return _write_set(set_id, infra, staged, extra)


def import_package(set_id: str, package: Path, infra: Path, sums_sha256: str, source_ref: Dict[str, str],
                   events_schema_version: int, status: str = "candidate", now: Optional[str] = None) -> dict:
    """Import the official `mandate-interface-package/1` (read-only source).

    Refused unless: SHA-256(SHA256SUMS) equals the pinned value; every listed
    file exists with its digest; manifest.json is listed and well-formed; each
    contract's wasm path/sha256/bytes agree with SHA256SUMS; the ABI decoded
    from each binary (format 2) equals the package spec JSON and the event
    descriptions of the manifest; the published salts are SHA-256 of their
    labels for the expected components."""
    package = Path(package)
    if not HEX64_RE.match(sums_sha256 or ""):
        raise ArtifactError("--sums-sha256 must be the pinned 64-hex digest of SHA256SUMS")
    sums_raw = (package / "SHA256SUMS").read_bytes()
    if sha256(sums_raw) != sums_sha256:
        raise ArtifactError("SHA256SUMS digest differs from the pinned value: package refused")
    sums = parse_sums(sums_raw.decode("utf-8"))
    problems = []
    for rel, digest in sorted(sums.items()):
        path = package / rel
        if not path.is_file():
            problems.append(f"{rel}: listed in SHA256SUMS but missing")
        elif sha256(path.read_bytes()) != digest:
            problems.append(f"{rel}: digest differs from SHA256SUMS")
    if "manifest.json" not in sums:
        problems.append("manifest.json is not covered by SHA256SUMS")
    if problems:
        raise ArtifactError("package integrity refused:\n  - " + "\n  - ".join(problems))
    manifest_raw = (package / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw.decode("utf-8"))
    if manifest.get("schema") != PACKAGE_SCHEMA:
        raise ArtifactError(f"package manifest schema must be {PACKAGE_SCHEMA}")
    by_file = {}
    for c in manifest.get("contracts", []):
        name = Path(((c.get("wasm") or {}).get("path")) or "").name
        role = next((r for r, f in ROLE_FILES.items() if f == name), None)
        if role is None or role in by_file:
            problems.append(f"manifest contract {c.get('name')!r}: unknown or duplicate wasm {name!r}")
            continue
        by_file[role] = c
    if sorted(by_file) != sorted(ROLE_FILES):
        problems.append(f"package must describe exactly the roles {sorted(ROLE_FILES)}")
    staged = {}
    for role, c in sorted(by_file.items()):
        w = c["wasm"]
        if sums.get(w["path"]) != w.get("sha256"):
            problems.append(f"{role}: manifest wasm sha256 differs from SHA256SUMS")
            continue
        data = (package / w["path"]).read_bytes()
        if len(data) != w.get("bytes"):
            problems.append(f"{role}: manifest wasm size differs from the file")
            continue
        try:
            inspected = _inspect(role, data, 2)
        except ArtifactError as exc:
            problems.append(f"{role}: {exc}")
            continue
        spec = c.get("spec_json") or {}
        if sums.get(spec.get("path")) != spec.get("sha256"):
            problems.append(f"{role}: spec_json not covered by SHA256SUMS")
        else:
            published = wasm.abi_from_cli_json((package / spec["path"]).read_text(encoding="utf-8"), 2)
            diffs = wasm.abi_differences(published, inspected["abi"])
            if diffs:
                problems.append(f"{role}: binary ABI differs from the package spec: " + "; ".join(diffs[:3]))
        rendered = sorted(wasm.render_event(n, e) for n, e in inspected["abi"]["events"].items())
        if sorted(c.get("events") or []) != rendered:
            problems.append(f"{role}: manifest event descriptions differ from the binary ABI")
        staged[role] = (data, inspected)
    salts = ((manifest.get("deployment") or {}).get("salts")) or {}
    published_salts = {}
    for role, comp in SALT_COMPONENTS.items():
        entry = salts.get(comp) or {}
        label, hex_ = entry.get("label"), entry.get("hex")
        if not label or sha256(str(label).encode("utf-8")) != hex_ or not str(label).endswith(":" + comp):
            problems.append(f"published salt for {comp} is not SHA-256 of its label")
        published_salts[comp] = {"label": label, "hex": hex_}
    if problems:
        raise ArtifactError("package import refused:\n  - " + "\n  - ".join(problems))
    extra = {
        "status": status,
        "imported_at": _now(now),
        "abi_format": 2,
        "source": dict(source_ref),
        "package": {
            "schema": manifest["schema"], "name": manifest.get("package"), "version": manifest.get("version"),
            "task": manifest.get("task"), "status": manifest.get("status"),
            "network_validated": manifest.get("network_validated"),
            "sha256sums_sha256": sums_sha256, "manifest_sha256": sha256(manifest_raw),
            "files_verified": len(sums), "events_schema_version": events_schema_version,
            "published_salts": published_salts,
            "deployment_order": (manifest.get("deployment") or {}).get("order"),
        },
    }
    return _write_set(set_id, infra, staged, extra)


def load_set(infra: Path, set_id: str) -> dict:
    path = set_dir(infra, set_id) / "artifact-set.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ArtifactError(f"artifact set {set_id} not found")
    if data.get("schema_version") != SET_SCHEMA or data.get("id") != set_id:
        raise ArtifactError(f"artifact set {set_id}: invalid manifest")
    return data


def abi_format_of(infra: Path, set_id: str) -> int:
    return int(load_set(infra, set_id).get("abi_format", 1))


def reference_abi(infra: Path, set_id: str, role: str) -> dict:
    return json.loads((set_dir(infra, set_id) / "abi" / f"{role}.json").read_text(encoding="utf-8"))


def verify_set(infra: Path, set_id: str, toolchain: Optional[dict] = None) -> List[str]:
    """Every check from scratch: bytes, module, ABI, metadata, distinct roles."""
    problems = []
    data = load_set(infra, set_id)
    fmt = int(data.get("abi_format", 1))
    root = set_dir(infra, set_id)
    if sorted(data.get("artifacts", {})) != sorted(ROLE_FILES):
        return [f"artifact set must contain exactly the roles {sorted(ROLE_FILES)}"]
    for role, e in sorted(data["artifacts"].items()):
        path = root / e["file"]
        if e["file"] != ROLE_FILES[role]:
            problems.append(f"{role}: file must be {ROLE_FILES[role]}")
        if not path.is_file():
            problems.append(f"{role}: {e['file']} missing")
            continue
        raw = path.read_bytes()
        if sha256(raw) != e["sha256"] or len(raw) != e["size_bytes"]:
            problems.append(f"{role}: bytes differ from the set manifest")
            continue
        try:
            inspected = _inspect(role, raw, fmt)
        except ArtifactError as exc:
            problems.append(f"{role}: {exc}")
            continue
        try:
            ref = reference_abi(infra, set_id, role)
        except FileNotFoundError:
            problems.append(f"{role}: reference ABI missing")
            continue
        if sha256(canonical(ref).encode()) != e["abi_sha256"]:
            problems.append(f"{role}: reference ABI file differs from the set manifest")
        diffs = wasm.abi_differences(ref, inspected["abi"])
        if diffs:
            problems.append(f"{role}: embedded ABI differs from the reference: " + "; ".join(diffs[:3]))
        if inspected["abi"]["functions"]["__constructor"]["inputs"] != e["constructor"]:
            problems.append(f"{role}: constructor differs from the set manifest")
        if inspected["env_meta"].get("protocol") != e["protocol"]:
            problems.append(f"{role}: interface protocol differs from the set manifest")
        if toolchain:
            meta = inspected["meta"]
            if meta.get("rsver") != toolchain["rustc"]["exact"]:
                problems.append(f"{role}: built with rustc {meta.get('rsver')}, reference {toolchain['rustc']['exact']}")
            tested = toolchain["stellar_cli"].get("tested")
            if tested and not str(meta.get("cliver", "")).startswith(tested + "#"):
                problems.append(f"{role}: built with stellar-cli {meta.get('cliver')}, reference {tested}")
            sdk = toolchain["cargo_lock"].get("soroban-sdk")
            if sdk and not str(meta.get("rssdkver", "")).startswith(sdk + "#"):
                problems.append(f"{role}: built with soroban-sdk {meta.get('rssdkver')}, reference {sdk}")
    shas = [e["sha256"] for e in data["artifacts"].values()]
    if len(set(shas)) != len(shas):
        problems.append("two roles have identical bytes")
    return problems
