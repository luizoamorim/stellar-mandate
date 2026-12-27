"""Stellar strkey (SEP-23) helpers and offline contract-ID derivation.

Only public data is handled here. Secret seeds are recognised solely so that
the sanitizer can refuse or redact them; this module never decodes them.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct

VERSION_BYTES = {
    "account": 6 << 3,  # G...
    "seed": 18 << 3,  # S... (recognised only, never produced here)
    "contract": 2 << 3,  # C...
}
PREFIX = {"account": "G", "seed": "S", "contract": "C"}
STRKEY_RE = re.compile(r"^[A-Z2-7]{56}$")
HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
HEX40_RE = re.compile(r"^[0-9a-f]{40}$")


def crc16_xmodem(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
    return crc


def encode(kind: str, payload: bytes) -> str:
    if kind == "seed":
        raise ValueError("refusing to encode secret seeds")
    if len(payload) != 32:
        raise ValueError("strkey payload must be 32 bytes")
    body = bytes([VERSION_BYTES[kind]]) + payload
    raw = body + struct.pack("<H", crc16_xmodem(body))
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def decode(kind: str, value: str) -> bytes:
    if kind == "seed":
        raise ValueError("refusing to decode secret seeds")
    if not isinstance(value, str) or not STRKEY_RE.match(value):
        raise ValueError("not a 56-character strkey")
    if value[0] != PREFIX[kind]:
        raise ValueError(f"expected prefix {PREFIX[kind]}")
    try:
        raw = base64.b32decode(value)  # 35 bytes == 56 chars, never padded
    except binascii.Error as exc:
        raise ValueError("invalid base32") from exc
    body, checksum = raw[:-2], raw[-2:]
    if body[0] != VERSION_BYTES[kind]:
        raise ValueError("wrong version byte")
    if struct.pack("<H", crc16_xmodem(body)) != checksum:
        raise ValueError("bad checksum")
    if base64.b32encode(raw).decode("ascii").rstrip("=") != value:
        raise ValueError("non-canonical encoding")
    return body[1:]


def is_valid(kind: str, value) -> bool:
    try:
        decode(kind, value)
        return True
    except (ValueError, TypeError):
        return False


def network_id(passphrase: str) -> bytes:
    return hashlib.sha256(passphrase.encode("utf-8")).digest()


def parse_salt(salt: str) -> bytes:
    if not re.match(r"^[0-9a-fA-F]{64}$", salt or ""):
        raise ValueError("salt must be 32 bytes as 64 hex characters")
    return bytes.fromhex(salt)


def contract_id_from_account(passphrase: str, deployer: str, salt_hex: str) -> str:
    """Contract ID for ContractIdPreimage::FromAddress(account deployer, salt).

    XDR layout of HashIdPreimage::ContractId:
      int32 ENVELOPE_TYPE_CONTRACT_ID (8)
      Hash networkID
      int32 CONTRACT_ID_PREIMAGE_FROM_ADDRESS (0)
      int32 SC_ADDRESS_TYPE_ACCOUNT (0)
      int32 PUBLIC_KEY_TYPE_ED25519 (0)
      uint256 ed25519
      uint256 salt
    This only applies when the deploying address is a classic account that
    submits the CreateContract host function directly (not a factory).
    """
    key = decode("account", deployer)
    preimage = (
        struct.pack(">i", 8)
        + network_id(passphrase)
        + struct.pack(">i", 0)
        + struct.pack(">i", 0)
        + struct.pack(">i", 0)
        + key
        + parse_salt(salt_hex)
    )
    return encode("contract", hashlib.sha256(preimage).digest())
