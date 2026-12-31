"""Cross-process lock for a shared append-only JSONL file (COCH-42).

The agent appends voice feedback to `feedback/<date>.jsonl` while the API may rewrite that same
file to drop one athlete's lines on account deletion; they are different processes (and
containers) sharing one volume. Both take an exclusive `flock` on `<file>.lock` next to it, so a
rewrite never loses a line appended while it was filtering.
"""

from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def lock_path(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """Hold an exclusive lock for `path` (blocking). Creates the lock file and its directory."""
    lock = lock_path(path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
