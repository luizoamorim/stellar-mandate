"""Durable, single-writer file updates (F-03 checkpoint, C-01 delivery).

* `atomic_write_bytes`: unique temporary file in the SAME directory (never a
  fixed name two writers could share), write, fsync(file), rename over the
  target, fsync(directory). A crash leaves either the old or the new file,
  never a mixture; the temporary file is removed on any failure.
* `exclusive_writer`: advisory exclusive lock (flock) held for the whole
  update. A second writer is refused immediately instead of interleaving.
  The lock is released by the kernel if the process dies, so no stale lock
  can block recovery.
"""

from __future__ import annotations

import contextlib
import fcntl
import os
import tempfile
from pathlib import Path
from typing import Iterator

from .errors import EvidenceError


class ConcurrentWriter(EvidenceError):
    """Another process (or thread) holds the writer lock."""


def fsync_dir(directory: Path) -> None:
    fd = os.open(str(directory), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write_bytes(path: Path, data: bytes, mode: int = 0o644) -> None:
    path = Path(path)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)
        raise
    fsync_dir(path.parent)


@contextlib.contextmanager
def exclusive_writer(lock_path: Path) -> Iterator[None]:
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ConcurrentWriter(f"another writer holds {lock_path.name}; single writer only")
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
