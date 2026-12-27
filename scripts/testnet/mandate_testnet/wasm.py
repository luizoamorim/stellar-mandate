"""Offline WebAssembly module checks and Soroban contract ABI extraction.

Pure Python, no CLI: the module is walked section by section (a header with
a malformed body is rejected), and the Soroban custom sections are decoded:

  contractspecv0     stream of XDR ScSpecEntry (functions, UDTs, errors, events)
  contractenvmetav0  XDR ScEnvMetaEntry (interface version: protocol)
  contractmetav0     XDR ScMetaEntry {key, val} (rsver, rssdkver, cliver, ...)

The decoder follows Stellar-contract-spec.x / Stellar-contract-meta.x. It is
cross-checked in the tests against the JSON printed by
`stellar contract info interface --output json` (CLI 28.1.0) for the four
TASK-004 binaries, so a divergence in this reading is caught.

`normalize_abi` turns either source (this decoder or the CLI JSON) into one
canonical, comparable shape.
"""

from __future__ import annotations

import json
import struct
from typing import Dict, List, Optional, Tuple

from .errors import ArtifactError

MAGIC = b"\x00asm"
VERSION_1 = b"\x01\x00\x00\x00"
KNOWN_SECTION_IDS = set(range(0, 13))  # custom(0) .. data count(12)

PRIMITIVES = {
    0: "val", 1: "bool", 2: "void", 3: "error", 4: "u32", 5: "i32", 6: "u64", 7: "i64",
    8: "timepoint", 9: "duration", 10: "u128", 11: "i128", 12: "u256", 13: "i256",
    14: "bytes", 16: "string", 17: "symbol", 19: "address", 20: "muxed_address",
}
OPTION, RESULT, VEC, MAP, TUPLE, BYTES_N, UDT = 1000, 1001, 1002, 1004, 1005, 1006, 2000


def _leb_u32(data: bytes, pos: int) -> Tuple[int, int]:
    result = shift = 0
    for i in range(5):
        if pos >= len(data):
            raise ArtifactError("malformed WASM: truncated LEB128")
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
    raise ArtifactError("malformed WASM: LEB128 too long")


def sections(data: bytes) -> List[Tuple[int, str, bytes]]:
    """(id, custom name or '', payload) for every section; raises on any malformation."""
    if data[:4] != MAGIC:
        raise ArtifactError("not a WebAssembly module (magic)")
    if data[4:8] != VERSION_1:
        raise ArtifactError("unsupported WebAssembly version")
    pos, out, last_id = 8, [], 0
    while pos < len(data):
        sid = data[pos]
        pos += 1
        if sid not in KNOWN_SECTION_IDS:
            raise ArtifactError(f"malformed WASM: unknown section id {sid}")
        size, pos = _leb_u32(data, pos)
        end = pos + size
        if end > len(data):
            raise ArtifactError("malformed WASM: section exceeds the file")
        payload = data[pos:end]
        name = ""
        if sid == 0:
            nlen, p = _leb_u32(payload, 0)
            if p + nlen > len(payload):
                raise ArtifactError("malformed WASM: custom section name")
            name = payload[p:p + nlen].decode("utf-8", "replace")
            payload = payload[p + nlen:]
        else:
            if sid != 12 and last_id and sid < last_id and last_id != 12:
                raise ArtifactError("malformed WASM: sections out of order")
            last_id = sid
        out.append((sid, name, payload))
        pos = end
    ids = {s[0] for s in out}
    for required in (1, 3, 7, 10):  # type, function, export, code
        if required not in ids:
            raise ArtifactError(f"malformed WASM: missing section {required}")
    return out


class _Xdr:
    def __init__(self, data: bytes):
        self.data, self.pos = data, 0

    def done(self) -> bool:
        return self.pos >= len(self.data)

    def u32(self) -> int:
        if self.pos + 4 > len(self.data):
            raise ArtifactError("contract spec XDR truncated")
        (v,) = struct.unpack(">I", self.data[self.pos:self.pos + 4])
        self.pos += 4
        return v

    def string(self, limit: int = 1 << 20) -> str:
        n = self.u32()
        if n > limit or self.pos + n > len(self.data):
            raise ArtifactError("contract spec XDR string out of bounds")
        raw = self.data[self.pos:self.pos + n]
        self.pos += n + (-n % 4)
        return raw.decode("utf-8", "replace")

    def array(self, item, limit: int = 1000) -> list:
        n = self.u32()
        if n > limit:
            raise ArtifactError("contract spec XDR array too long")
        return [item() for _ in range(n)]


def _type(x: _Xdr):
    t = x.u32()
    if t in PRIMITIVES:
        return PRIMITIVES[t]
    if t == OPTION:
        return {"option": _type(x)}
    if t == RESULT:
        return {"result": [_type(x), _type(x)]}
    if t == VEC:
        return {"vec": _type(x)}
    if t == MAP:
        return {"map": [_type(x), _type(x)]}
    if t == TUPLE:
        return {"tuple": x.array(lambda: _type(x), 12)}
    if t == BYTES_N:
        return {"bytes_n": x.u32()}
    if t == UDT:
        return {"udt": x.string(60)}
    raise ArtifactError(f"unknown ScSpecType {t}")


def _entry(x: _Xdr) -> dict:
    kind = x.u32()
    if kind == 0:  # function_v0
        doc, name = x.string(), x.string(32)
        inputs = x.array(lambda: {"doc": x.string(), "name": x.string(30), "type": _type(x)}, 10)
        outputs = x.array(lambda: _type(x), 1)
        return {"kind": "function", "name": name, "inputs": [{"name": i["name"], "type": i["type"]} for i in inputs],
                "outputs": outputs}
    if kind == 1:  # udt_struct_v0
        x.string(); lib = x.string(80); name = x.string(60)  # noqa: E702
        fields = x.array(lambda: (x.string(), x.string(30), _type(x)), 40)
        return {"kind": "struct", "name": name, "lib": lib, "fields": [{"name": f[1], "type": f[2]} for f in fields]}
    if kind == 2:  # udt_union_v0
        x.string(); lib = x.string(80); name = x.string(60)  # noqa: E702

        def case():
            ck = x.u32()
            x.string()
            cname = x.string(60)
            types = x.array(lambda: _type(x), 12) if ck == 1 else []
            return {"name": cname, "types": types}

        return {"kind": "union", "name": name, "lib": lib, "cases": x.array(case, 50)}
    if kind in (3, 4):  # udt_enum_v0 / udt_error_enum_v0
        x.string(); lib = x.string(80); name = x.string(60)  # noqa: E702
        cases = x.array(lambda: (x.string(), x.string(60), x.u32()), 50)
        return {"kind": "enum" if kind == 3 else "error_enum", "name": name, "lib": lib,
                "cases": [{"name": c[1], "value": c[2]} for c in cases]}
    if kind == 5:  # event_v0
        x.string(); lib = x.string(80); name = x.string(32)  # noqa: E702
        prefix = x.array(lambda: x.string(32), 2)
        params = x.array(lambda: {"doc": x.string(), "name": x.string(30), "type": _type(x), "location": x.u32()}, 50)
        fmt = x.u32()
        return {"kind": "event", "name": name, "lib": lib, "prefix_topics": prefix,
                "params": [{"name": p["name"], "type": p["type"], "location": p["location"]} for p in params],
                "data_format": fmt}
    raise ArtifactError(f"unknown ScSpecEntry kind {kind}")


def decode_spec(payload: bytes) -> List[dict]:
    x = _Xdr(payload)
    entries = []
    while not x.done():
        entries.append(_entry(x))
    return entries


def decode_env_meta(payload: bytes) -> dict:
    x = _Xdr(payload)
    out = {}
    while not x.done():
        kind = x.u32()
        if kind != 0:
            raise ArtifactError(f"unknown ScEnvMetaEntry kind {kind}")
        out["protocol"] = x.u32()
        out["pre_release"] = x.u32()
    return out


def decode_meta(payload: bytes) -> Dict[str, str]:
    x = _Xdr(payload)
    out: Dict[str, str] = {}
    while not x.done():
        kind = x.u32()
        if kind != 0:
            raise ArtifactError(f"unknown ScMetaEntry kind {kind}")
        key = x.string(1 << 16)
        out[key] = x.string(1 << 16)
    return out


def inspect_contract(data: bytes) -> dict:
    """Full offline inspection: well-formed module + decoded Soroban sections."""
    secs = sections(data)
    custom = {}
    for sid, name, payload in secs:
        if sid == 0 and name in ("contractspecv0", "contractenvmetav0", "contractmetav0"):
            custom[name] = custom.get(name, b"") + payload
    if "contractspecv0" not in custom:
        raise ArtifactError("not a Soroban contract: no contractspecv0 section")
    return {
        "spec": decode_spec(custom["contractspecv0"]),
        "env_meta": decode_env_meta(custom.get("contractenvmetav0", b"")),
        "meta": decode_meta(custom.get("contractmetav0", b"")),
    }


# normalised ABI ---------------------------------------------------------------

def _norm_type(t):
    """Canonical type from either the decoder or the CLI JSON."""
    if isinstance(t, str):
        return t
    if not isinstance(t, dict) or len(t) != 1:
        raise ArtifactError(f"unrecognised type shape {t!r}")
    (k, v), = t.items()
    if k == "option":
        return {"option": _norm_type(v["value_type"] if isinstance(v, dict) and "value_type" in v else v)}
    if k == "vec":
        return {"vec": _norm_type(v["element_type"] if isinstance(v, dict) and "element_type" in v else v)}
    if k == "result":
        if isinstance(v, dict):
            return {"result": [_norm_type(v["ok_type"]), _norm_type(v["error_type"])]}
        return {"result": [_norm_type(v[0]), _norm_type(v[1])]}
    if k == "map":
        if isinstance(v, dict):
            return {"map": [_norm_type(v["key_type"]), _norm_type(v["value_type"])]}
        return {"map": [_norm_type(v[0]), _norm_type(v[1])]}
    if k == "tuple":
        items = v["value_types"] if isinstance(v, dict) else v
        return {"tuple": [_norm_type(i) for i in items]}
    if k == "bytes_n":
        return {"bytes_n": v["n"] if isinstance(v, dict) else v}
    if k == "udt":
        return {"udt": v["name"] if isinstance(v, dict) else v}
    raise ArtifactError(f"unrecognised type kind {k}")


EVENT_LOCATIONS = {0: "data", 1: "topic_list", "data": "data", "topic_list": "topic_list"}
EVENT_DATA_FORMATS = {0: "single_value", 1: "vec", 2: "map", "single_value": "single_value", "vec": "vec", "map": "map"}
ABI_FORMATS = (1, 2)


def _norm_event(body: dict, abi_format: int):
    if abi_format < 2:  # format 1 (task-004 references): parameter names only
        return sorted(p["name"] for p in body.get("params", []))
    params = []
    for p in body.get("params", []):
        loc = EVENT_LOCATIONS.get(p.get("location"))
        if loc is None:
            raise ArtifactError(f"event {body.get('name')}: unknown parameter location {p.get('location')!r}")
        params.append([p["name"], _norm_type(p.get("type", p.get("type_"))), loc])
    fmt = EVENT_DATA_FORMATS.get(body.get("data_format"))
    if fmt is None:
        raise ArtifactError(f"event {body.get('name')}: unknown data format {body.get('data_format')!r}")
    return {"prefix_topics": list(body.get("prefix_topics", [])), "params": params, "data_format": fmt}


def detect_format(reference: dict) -> int:
    """Format of a committed reference ABI (format 1 stores event parameter names as a list)."""
    events = list((reference.get("events") or {}).values())
    return 1 if events and all(isinstance(e, list) for e in events) else 2


def render_event(name: str, ev: dict) -> str:
    """Same text as the package manifest (mandate-interface-package/1):
    `Name topics [t] params [p: type @topic|@data, ...] data map`."""
    rust = {"address": "Address", "string": "String", "symbol": "Symbol", "bytes": "Bytes", "muxed_address": "MuxedAddress"}

    def t(x):
        if isinstance(x, str):
            return rust.get(x, x)
        if isinstance(x, dict) and "udt" in x:
            return x["udt"]
        return json.dumps(x, sort_keys=True)
    params = ", ".join(f"{n}: {t(ty)} @{'topic' if loc == 'topic_list' else 'data'}" for n, ty, loc in ev["params"])
    return f"{name} topics [{', '.join(ev['prefix_topics'])}] params [{params}] data {ev['data_format'].replace('_', '-')}"


def normalize_abi(entries: List[dict], abi_format: int = 1) -> dict:
    """{functions, structs, unions, enums, errors, events}, keyed by name and
    sorted, without docs. Accepts decoder entries or CLI JSON entries.
    abi_format 2 compares events fully (parameter order, types, location,
    prefix topics, data format); format 1 keeps the task-004 references."""
    if abi_format not in ABI_FORMATS:
        raise ArtifactError(f"unknown ABI format {abi_format}")
    abi = {"functions": {}, "structs": {}, "unions": {}, "enums": {}, "errors": {}, "events": {}}
    for e in entries:
        if "kind" in e:
            kind, body = e["kind"], e
        else:
            (k, body), = e.items()
            kind = {"function_v0": "function", "udt_struct_v0": "struct", "udt_union_v0": "union",
                    "udt_enum_v0": "enum", "udt_error_enum_v0": "error_enum", "event_v0": "event"}.get(k)
            if kind is None:
                raise ArtifactError(f"unknown spec entry {k}")
        name = body["name"]
        if kind == "function":
            abi["functions"][name] = {
                "inputs": [[i["name"], _norm_type(i.get("type", i.get("type_")))] for i in body["inputs"]],
                "outputs": [_norm_type(o) for o in body.get("outputs", [])],
            }
        elif kind == "struct":
            abi["structs"][name] = sorted([[f["name"], _norm_type(f.get("type", f.get("type_")))] for f in body["fields"]])
        elif kind == "union":
            cases = []
            for c in body["cases"]:
                if "name" in c:
                    cases.append([c["name"], [_norm_type(t) for t in c.get("types", [])]])
                else:
                    (ck, cb), = c.items()
                    raw = cb.get("type", cb.get("type_", cb.get("types", [])))
                    cases.append([cb["name"], [_norm_type(t) for t in (raw if isinstance(raw, list) else [raw])]])
            abi["unions"][name] = cases
        elif kind in ("enum", "error_enum"):
            target = "errors" if kind == "error_enum" else "enums"
            abi[target][name] = sorted([[c["name"], c["value"]] for c in body["cases"]], key=lambda c: c[1])
        elif kind == "event":
            abi["events"][name] = _norm_event(body, abi_format)
    return {k: dict(sorted(v.items())) for k, v in abi.items()}


def abi_from_cli_json(text: str, abi_format: int = 1) -> dict:
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if l.lstrip().startswith(("[", "{"))), None)
    if start is None:
        raise ArtifactError("contract interface output is not JSON")
    try:
        doc = json.loads("\n".join(lines[start:]))
    except json.JSONDecodeError:
        raise ArtifactError("contract interface output is not JSON")
    return normalize_abi(doc if isinstance(doc, list) else [doc], abi_format)


def abi_differences(expected: dict, actual: dict) -> List[str]:
    """Human-readable differences: missing/extra functions, inputs, types,
    outputs, UDT fields, union cases, error codes, events."""
    diffs = []
    for section in ("functions", "structs", "unions", "enums", "errors", "events"):
        exp, act = expected.get(section, {}), actual.get(section, {})
        for name in sorted(set(exp) - set(act)):
            diffs.append(f"{section}.{name}: missing")
        for name in sorted(set(act) - set(exp)):
            diffs.append(f"{section}.{name}: unexpected")
        for name in sorted(set(exp) & set(act)):
            if exp[name] != act[name]:
                diffs.append(f"{section}.{name}: {json.dumps(exp[name], sort_keys=True)} != {json.dumps(act[name], sort_keys=True)}")
    return diffs
