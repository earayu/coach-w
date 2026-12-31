"""Erase what the voice coach kept on disk about one athlete when their account is deleted
(`DELETE /v1/me`, COCH-42), so "delete my account" also means the conversations.

Layout under `COACHW_TRANSCRIPT_DIR` (`agent/transcript.py`, `agent/memory.py`):
- `<YYYY-MM-DD>/<room>.jsonl`: one session; its first line names the athlete. Removed whole.
- `memory/<athlete_id>.json`: requests the coach keeps between sessions. Removed.
- `feedback/<YYYY-MM-DD>.jsonl`: one line per voice note, each naming its athlete. Only that
  athlete's lines are removed.

Only runs where the API can see that directory (the same volume as the agent). Errors are logged
with counts only, never raised: the account rows are already gone by then.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from coachw.session import parse_athlete_id

logger = logging.getLogger("coachw.api.auth")


def _header_athlete(path: Path) -> str | None:
    with path.open(encoding="utf-8") as f:
        first = f.readline()
    try:
        record = json.loads(first)
    except json.JSONDecodeError:
        return None
    return record.get("athlete_id") if isinstance(record, dict) else None


def _drop_lines(path: Path, athlete_id: str) -> int:
    kept: list[str] = []
    dropped = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                kept.append(line)
                continue
            if isinstance(record, dict) and record.get("athlete_id") == athlete_id:
                dropped += 1
            else:
                kept.append(line)
    if dropped:
        tmp = path.with_suffix(".jsonl.tmp")
        tmp.write_text("".join(kept), encoding="utf-8")
        os.replace(tmp, path)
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
        except OSError as e:
            logger.warning("could not erase a voice file: %s", type(e).__name__)
    return removed
