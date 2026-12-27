"""Subprocess execution with explicit failure propagation.

Rules:
  * argv lists only (never shell=True), so no quoting or injection surprises.
  * a non-zero exit, a missing binary or a timeout always raises CommandFailed;
    callers cannot silently ignore a failure unless they pass check=False.
  * stderr/stdout tails attached to errors are sanitized first.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Mapping, Optional, Sequence

from .errors import CommandFailed
from .sanitize import sanitize_text

DEFAULT_TIMEOUT = 600


@dataclass
class Result:
    argv: List[str]
    returncode: int
    stdout: str
    stderr: str
    duration_s: float


def tail(text: str, lines: int = 20) -> str:
    clean, _ = sanitize_text("\n".join((text or "").splitlines()[-lines:]))
    return clean


def run(
    argv: Sequence[str],
    *,
    env: Optional[Mapping[str, str]] = None,
    cwd: Optional[Path] = None,
    timeout: int = DEFAULT_TIMEOUT,
    check: bool = True,
    stdin_text: Optional[str] = None,
) -> Result:
    argv = [str(a) for a in argv]
    started = time.monotonic()
    try:
        cp = subprocess.run(
            argv,
            env=dict(env) if env is not None else None,
            cwd=str(cwd) if cwd else None,
            input=stdin_text,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise CommandFailed(f"command not found: {argv[0]}", returncode=127)
    except PermissionError:
        raise CommandFailed(f"command not executable: {argv[0]}", returncode=126)
    except subprocess.TimeoutExpired as exc:
        out = exc.stderr if isinstance(exc.stderr, str) else ""
        raise CommandFailed(f"command timed out after {timeout}s: {argv[0]}", returncode=124, stderr_tail=tail(out))
    result = Result(argv, cp.returncode, cp.stdout or "", cp.stderr or "", time.monotonic() - started)
    if check and cp.returncode != 0:
        raise CommandFailed(
            f"command failed with exit code {cp.returncode}: {' '.join(sanitize_text(a)[0] for a in argv[:4])} ...",
            returncode=cp.returncode,
            stderr_tail=tail(result.stderr),
        )
    return result


Runner = Callable[..., Result]
