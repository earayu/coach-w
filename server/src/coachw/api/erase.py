"""Erase what the voice coach kept on disk about one athlete when their account is deleted
(`DELETE /v1/me`, COCH-42), so "delete my account" also means the conversations.

Layout under `COACHW_TRANSCRIPT_DIR` (`agent/transcript.py`, `agent/memory.py`):
- `<YYYY-MM-DD>/<room>.jsonl`: one session; its first line names the athlete. Removed whole.
- `memory/<athlete_id>.json`: requests the coach keeps between sessions. Removed.
- `feedback/<YYYY-MM-DD>.jsonl`: one line per voice note, each naming its athlete. Only that
  athlete's lines are removed.

Only runs where the API can see that directory (the same volume as the agent). Errors (unreadable,
truncated or non-UTF-8 files included) are logged by type and skipped, never raised: the
account rows are already gone by then, and `DELETE /v1/me` must still answer 204.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import tempfile
from pathlib import Path

from coachw.filelock import locked
from coachw.session import parse_athlete_id

logger = logging.getLogger("coachw.api.auth")


def _header_athlete(path: Path) -> str | None:
    # bytes, then a lenient decode: a truncated or corrupt file must not stop the erase
    with path.open("rb") as f:
        first = f.readline().decode("utf-8", errors="replace")
    try:
        record = json.loads(first)
    except json.JSONDecodeError:
        return None
    return record.get("athlete_id") if isinstance(record, dict) else None


def _drop_lines(path: Path, athlete_id: str) -> int:
    """Rewrite a feedback file without this athlete's lines. Holds the file's lock for the whole
    read-filter-replace, so a line the agent appends meanwhile (`memory.py`) is never lost; lines
    that are not valid UTF-8 or JSON are kept byte for byte."""
    with locked(path):
        kept: list[bytes] = []
        dropped = 0
        with path.open("rb") as f:
            for line in f:
                try:
                    record = json.loads(line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    kept.append(line)
                    continue
                if isinstance(record, dict) and record.get("athlete_id") == athlete_id:
                    dropped += 1
                else:
                    kept.append(line)
        if dropped:
            fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
            try:
                with os.fdopen(fd, "wb") as out:
                    out.writelines(kept)
                os.chmod(tmp, path.stat().st_mode & 0o777)
                os.replace(tmp, path)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
        return dropped


def erase_voice_files(directory: Path, athlete_id: str) -> int:
    """Remove this athlete's sessions, kept requests and feedback lines; returns how many files
    or lines went. A malformed athlete id erases nothing (it is also a path component)."""
    try:
        athlete_id = parse_athlete_id(athlete_id)
    except ValueError:
        return 0
    if not directory.is_dir():
        return 0
    removed = 0
    memory = directory / "memory" / f"{athlete_id}.json"
    try:
        if memory.is_file():
            memory.unlink()
            removed += 1
    except OSError as e:
        logger.warning("could not erase kept requests: %s", type(e).__name__)
    for path in directory.glob("*/*.jsonl"):
        try:
            if path.parent.name == "feedback":
                removed += _drop_lines(path, athlete_id)
            elif path.parent.name != "memory" and _header_athlete(path) == athlete_id:
                path.unlink()
                removed += 1
        except (OSError, UnicodeDecodeError, ValueError) as e:
            logger.warning("could not erase a voice file: %s", type(e).__name__)
    return removed
