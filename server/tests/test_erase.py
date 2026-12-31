"""Account deletion also erases the voice coach's files about that athlete (COCH-42)."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from coachw.agent.memory import AthleteMemory
from coachw.agent.transcript import Transcript
from coachw.api.erase import erase_voice_files

ME = str(uuid.uuid4())
OTHER = str(uuid.uuid4())


def at(day: int) -> datetime:
    return datetime(2026, 12, day, 8, 0, tzinfo=UTC)


def test_erases_only_this_athletes_sessions_requests_and_feedback(tmp_path: Path):
    mine = Transcript(tmp_path, room="r-me", athlete_id=ME, clock=lambda: at(30))
    mine.add("user", "我想跑十公里")
    theirs = Transcript(tmp_path, room="r-other", athlete_id=OTHER, clock=lambda: at(30))
    theirs.add("user", "今天轻松跑")
    later = Transcript(tmp_path, room="r-me-2", athlete_id=ME, clock=lambda: at(31))
    later.add("coach", "好")
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / f"{ME}.json").write_text("{}", encoding="utf-8")
    (tmp_path / "memory" / f"{OTHER}.json").write_text("{}", encoding="utf-8")
    AthleteMemory(tmp_path, ME).note_feedback("加个按钮")
    AthleteMemory(tmp_path, OTHER).note_feedback("界面很好")

    assert erase_voice_files(tmp_path, ME) == 4  # two sessions, the requests, one feedback line

    assert not mine.path.exists() and not later.path.exists()
    assert theirs.path.exists()
    assert not (tmp_path / "memory" / f"{ME}.json").exists()
    assert (tmp_path / "memory" / f"{OTHER}.json").exists()
    feedback = [
        json.loads(line)
        for path in (tmp_path / "feedback").glob("*.jsonl")
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert [r["athlete_id"] for r in feedback] == [OTHER]
    # nothing left to erase the second time
    assert erase_voice_files(tmp_path, ME) == 0


def test_a_bad_athlete_id_or_missing_directory_erases_nothing(tmp_path: Path):
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "x.json").write_text("{}", encoding="utf-8")
    assert erase_voice_files(tmp_path, "../memory/x") == 0
    assert (tmp_path / "memory" / "x.json").exists()
    assert erase_voice_files(tmp_path / "missing", ME) == 0
