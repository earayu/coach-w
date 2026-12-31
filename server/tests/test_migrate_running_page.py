"""Importing the COCH-23 running_page JSON files into PostgreSQL (COCH-25)."""

import hashlib
import json
import uuid
from pathlib import Path

import psycopg
import pytest

from coachw.api import migrate_running_page as cli
from coachw.db.database import Database
from coachw.workouts.store import WorkoutStore

OWNER = str(uuid.uuid4())
FIXTURE = Path(__file__).resolve().parents[2] / "protocol" / "running_page" / "workouts_hae_v2.json"


def write_store(root: Path, workouts: list[dict]) -> None:
    """Files exactly as the COCH-23 store wrote them: sha256(id).json, compact JSON."""
    folder = root / "workouts"
    folder.mkdir(parents=True)
    for w in workouts:
        name = hashlib.sha256(w["id"].encode()).hexdigest()
        text = json.dumps(w, ensure_ascii=False, separators=(",", ":"))
        (folder / f"{name}.json").write_text(text, encoding="utf-8")


def synthetic(n: int) -> list[dict]:
    base = json.loads(FIXTURE.read_text())["data"]["workouts"]
    out = []
    for i in range(n):
        w = json.loads(json.dumps(base[i % 2]))
        w["id"] = f"6F1C2B9E-0000-4000-8000-{i:012d}"
        day = 1 + i % 28
        w["start"] = f"2026-{1 + i % 12:02d}-{day:02d} 07:30:00 +0800"
        w["end"] = f"2026-{1 + i % 12:02d}-{day:02d} 08:00:00 +0800"
        out.append(w)
    return out


NAME = "owner-invite-name"


def args(tmp_path: Path, database_url: str, *more: str) -> list[str]:
    return [
        *("--data-dir", str(tmp_path), "--athlete-id", OWNER, "--invite-name", NAME),
        *("--database-url", database_url, *more),
    ]


def invite_of(url: str, athlete: str):
    with psycopg.connect(url) as conn:
        row = conn.execute("SELECT invite_name FROM users WHERE athlete_id = %s", (athlete,))
        return row.fetchone()


@pytest.fixture
def url(databases) -> str:
    return databases.create()


def test_imports_112_runs_losslessly_and_idempotently(tmp_path, url, capsys):
    runs = synthetic(112)
    write_store(tmp_path, runs)
    assert cli.main(args(tmp_path, url)) == 0
    first = json.loads(capsys.readouterr().out)
    assert first == {
        "files": 112,
        "invalid": 0,
        "valid": 112,
        "created": 112,
        "updated": 0,
        "unchanged": 0,
    }
    assert cli.main(args(tmp_path, url)) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["unchanged"] == 112 and again["created"] == again["updated"] == 0

    # lossless: the export gives back exactly the files, oldest first
    db = Database(url).open()
    try:
        exported = WorkoutStore(db).export([OWNER])
    finally:
        db.close()
    expected = sorted(runs, key=lambda w: (w["start"], w["id"]))
    assert exported == expected
    assert invite_of(url, OWNER) == (NAME,)


def test_binds_rows_that_have_no_invite_yet_and_refuses_another(tmp_path, url, capsys):
    write_store(tmp_path, synthetic(2))
    db = Database(url).open()
    try:
        db.migrate()
        with db.connection() as conn:
            conn.execute("INSERT INTO users (athlete_id) VALUES (%s)", (OWNER,))
    finally:
        db.close()
    assert cli.main(args(tmp_path, url)) == 0
    assert invite_of(url, OWNER) == (NAME,)
    with pytest.raises(SystemExit):  # already bound: someone else's name is refused
        cli.main(args(tmp_path, url, "--invite-name", "someone-else"))  # the last flag wins
    assert "another invite" in capsys.readouterr().err
    assert invite_of(url, OWNER) == (NAME,)


def test_invite_name_comes_from_the_invites_when_there_is_one():
    assert cli.invite_name(" given ", "") == "given"
    assert cli.invite_name("", "code-000000001:earayu:90") == "earayu"
    assert cli.invite_name("", "code-000000001:earayu:90,code-000000002:earayu:30") == "earayu"
    with pytest.raises(ValueError):
        cli.invite_name("", "code-000000001:earayu:90,code-000000002:friend:30")
    with pytest.raises(ValueError):
        cli.invite_name("", "")


def test_files_are_left_in_place(tmp_path, url, capsys):
    write_store(tmp_path, synthetic(3))
    before = sorted(p.name for p in (tmp_path / "workouts").iterdir())
    cli.main(args(tmp_path, url))
    assert sorted(p.name for p in (tmp_path / "workouts").iterdir()) == before


def test_invalid_files_are_counted_not_imported(tmp_path, url, capsys):
    write_store(tmp_path, synthetic(2))
    (tmp_path / "workouts" / "broken.json").write_text("{not json", encoding="utf-8")
    assert cli.main(args(tmp_path, url)) == 1
    out = capsys.readouterr().out
    counts = json.loads(out)
    assert counts["invalid"] == 1 and counts["created"] == 2
    assert "10.001" not in out  # never prints coordinates


def test_dry_run_writes_nothing(tmp_path, capsys):
    write_store(tmp_path, synthetic(2))
    argv = ["--data-dir", str(tmp_path), "--athlete-id", OWNER, "--invite-name", NAME]
    assert cli.main([*argv, "--dry-run"]) == 0
    counts = json.loads(capsys.readouterr().out)
    assert counts["valid"] == 2 and counts["created"] == 0


def test_owner_comes_from_the_allowlist_when_it_names_one():
    assert cli.owner("", f" {OWNER.upper()} ") == OWNER
    with pytest.raises(ValueError):
        cli.owner("", f"{OWNER},{uuid.uuid4()}")
    with pytest.raises(ValueError):
        cli.owner("", "")


def test_missing_folder_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        cli.read_workouts(tmp_path)
