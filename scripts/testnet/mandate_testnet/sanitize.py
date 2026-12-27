"""Redaction of credentials and personal data before anything is persisted.

Two entry points:
  * sanitize_text / sanitize_obj: return a redacted copy and a redaction count.
  * find_sensitive: report paths that still contain sensitive material. The
    evidence validator treats any finding as a hard failure.

Heuristics are deliberately conservative. Known limits are documented in
docs/TASK-007-EVIDENCE.md (e.g. a bare mnemonic is only caught when it is the
entire string value or follows a seed/mnemonic label).
"""

from __future__ import annotations

import re
from typing import Any, List, Tuple

SANITIZER_VERSION = 1
REDACTED = "[REDACTED]"

_NR = r"(?!\[REDACTED\])"  # never re-match an existing redaction (idempotence)

# Stellar secret seed: S + 55 base32 chars. Checksum is not required on purpose.
SECRET_SEED_RE = re.compile(r"(?<![A-Z2-7])S[A-Z2-7]{55}(?![A-Z2-7])")
URL_USERINFO_RE = re.compile(r"(?i)\b(https?://)" + _NR + r"[^/\s:@]+(?::[^/\s@]*)?@")
URL_SECRET_QUERY_RE = re.compile(
    r"(?i)([?&](?:api[_-]?key|apikey|key|token|access[_-]?token|secret|auth|signature)=)" + _NR + r"[^&\s#\"']+"
)
AUTH_HEADER_RE = re.compile(
    r"(?i)\b((?:authorization|proxy-authorization|x-api-key|api-key|x-auth-token)\s*[:=]\s*)"
    r"(?:(?:bearer|basic|token)\s+)?" + _NR + r"[^\s,;\"']+"
)
LABELLED_SECRET_RE = re.compile(
    r"(?i)\b((?:secret(?:[_ -]?key)?|private[_ -]?key|password)\s*[:=]\s*)"
    + _NR + r"(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
LABELLED_MNEMONIC_RE = re.compile(
    r"(?i)\b((?:seed(?:[_ -]?phrase)?|mnemonic|recovery[_ -]?phrase)\s*[:=]\s*)"
    + _NR + r"(\"[^\"]*\"|'[^']*'|[a-z]{3,8}(?:\s+[a-z]{3,8}){11,23}|[^\s,;]+)"
)
HOME_PATH_RE = re.compile(r"(?<![\w.])(/Users|/home)/[^/\s\"':]+")
MNEMONIC_WORD_COUNTS = {12, 15, 18, 21, 24}
MNEMONIC_WORD_RE = re.compile(r"^[a-z]{3,8}$")

SENSITIVE_KEYS = {
    "secret",
    "secret_key",
    "secretkey",
    "private_key",
    "privatekey",
    "seed",
    "seed_phrase",
    "mnemonic",
    "password",
    "passphrase_secret",
    "api_key",
    "apikey",
    "authorization",
    "rpc_header",
    "rpc_headers",
    "sign_with_key",
}


def _looks_like_bare_mnemonic(value: str) -> bool:
    words = value.strip().split()
    return len(words) in MNEMONIC_WORD_COUNTS and all(MNEMONIC_WORD_RE.match(w) for w in words)


def sanitize_text(text: str) -> Tuple[str, int]:
    if _looks_like_bare_mnemonic(text):
        return REDACTED, 1
    count = 0

    def sub(pattern, repl, value):
        nonlocal count
        value, n = pattern.subn(repl, value)
        count += n
        return value

    text = sub(LABELLED_SECRET_RE, lambda m: m.group(1) + REDACTED, text)
    text = sub(LABELLED_MNEMONIC_RE, lambda m: m.group(1) + REDACTED, text)
    text = sub(SECRET_SEED_RE, REDACTED, text)
    text = sub(URL_USERINFO_RE, lambda m: m.group(1) + REDACTED + "@", text)
    text = sub(URL_SECRET_QUERY_RE, lambda m: m.group(1) + REDACTED, text)
    text = sub(AUTH_HEADER_RE, lambda m: m.group(1) + REDACTED, text)
    text = sub(HOME_PATH_RE, "~", text)
    return text, count


def _is_sensitive_key(key: str) -> bool:
    return key.lower().replace("-", "_") in SENSITIVE_KEYS


def sanitize_obj(obj: Any) -> Tuple[Any, int]:
    if isinstance(obj, dict):
        out, total = {}, 0
        for key, value in obj.items():
            if _is_sensitive_key(str(key)) and value not in (None, "", REDACTED):
                out[key] = REDACTED
                total += 1
                continue
            clean, n = sanitize_obj(value)
            out[key] = clean
            total += n
        return out, total
    if isinstance(obj, list):
        out_list, total = [], 0
        for value in obj:
            clean, n = sanitize_obj(value)
            out_list.append(clean)
            total += n
        return out_list, total
    if isinstance(obj, str):
        return sanitize_text(obj)
    return obj, 0


def find_sensitive(obj: Any, path: str = "$") -> List[str]:
    """Paths whose value would be changed by sanitize_obj."""
    findings: List[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            child = f"{path}.{key}"
            if _is_sensitive_key(str(key)) and value not in (None, "", REDACTED):
                findings.append(child)
            else:
                findings.extend(find_sensitive(value, child))
    elif isinstance(obj, list):
        for index, value in enumerate(obj):
            findings.extend(find_sensitive(value, f"{path}[{index}]"))
    elif isinstance(obj, str):
        clean, n = sanitize_text(obj)
        if n or clean != obj:
            findings.append(path)
    return findings
