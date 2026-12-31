"""Account deletion also erases the voice coach's files about that athlete (COCH-42)."""

import json
import threading
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from coachw.agent.memory import AthleteMemory
from coachw.agent.transcript import Transcript
from coachw.api.erase import erase_voice_files
from coachw.filelock import locked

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


def _feedback_owners(directory: Path) -> list[str]:
    return [
        json.loads(line)["athlete_id"]
        for path in sorted((directory / "feedback").glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def test_erase_waits_for_an_append_in_progress_and_keeps_it(tmp_path: Path):
    AthleteMemory(tmp_path, ME, clock=lambda: at(30)).note_feedback("加个按钮")
    path = tmp_path / "feedback" / "2026-12-30.jsonl"
    done = threading.Event()
    with locked(path):  # the agent is mid-append
        worker = threading.Thread(target=lambda: (erase_voice_files(tmp_path, ME), done.set()))
        worker.start()
        time.sleep(0.2)
        assert not done.is_set()  # the rewrite waits for the lock instead of using a stale read
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": "x", "athlete_id": OTHER, "text": "并发写入"}) + "\n")
    worker.join(5)
    assert done.is_set()
    assert _feedback_owners(tmp_path) == [OTHER]
    assert not list((tmp_path / "feedback").glob("*.tmp"))


def test_concurrent_feedback_from_others_survives_repeated_erases(tmp_path: Path):
    AthleteMemory(tmp_path, ME, clock=lambda: at(30)).note_feedback("第一条")
    notes = 60

    def others() -> None:
        for i in range(notes):
            # a new memory per note: the 60-second dedup would swallow repeats
            AthleteMemory(tmp_path, OTHER, clock=lambda: at(30)).note_feedback(f"意见{i}号")

    def mine() -> None:
        for i in range(notes):
            AthleteMemory(tmp_path, ME, clock=lambda: at(30)).note_feedback(f"我的{i}")
            erase_voice_files(tmp_path, ME)

    threads = [threading.Thread(target=others), threading.Thread(target=mine)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    erase_voice_files(tmp_path, ME)
    assert _feedback_owners(tmp_path) == [OTHER] * notes


def test_corrupt_or_truncated_files_do_not_stop_the_erase(tmp_path: Path):
    mine = Transcript(tmp_path, room="r-me", athlete_id=ME, clock=lambda: at(30))
    mine.add("user", "好")
    day = tmp_path / "2026-12-30"
    (day / "broken.jsonl").write_bytes(b'\xff\xfe{"athlete_id": "x"\n\xe4\xbd')
    (day / "truncated.jsonl").write_bytes(b'{"type": "session", "athlete_id": "' + b"\xe4")
    (tmp_path / "feedback").mkdir()
    feedback = tmp_path / "feedback" / "2026-12-30.jsonl"
    other = json.dumps({"athlete_id": OTHER, "text": "ok"}).encode() + b"\n"
    feedback.write_bytes(
        b"\xff not utf-8\n" + json.dumps({"athlete_id": ME, "text": "x"}).encode() + b"\n" + other
    )

    assert erase_voice_files(tmp_path, ME) == 2  # my session and my feedback line

    assert not mine.path.exists()
    assert (day / "broken.jsonl").exists() and (day / "truncated.jsonl").exists()
    assert feedback.read_bytes() == b"\xff not utf-8\n" + other  # foreign bytes kept as they were
