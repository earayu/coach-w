"""Import the running_page JSON files (COCH-23) into PostgreSQL (COCH-25). Safe to repeat.

    python -m coachw.api.migrate_running_page [--data-dir DIR] [--athlete-id UUID]
        [--invite-name NAME] [--database-url URL] [--dry-run]

Before COCH-25 every run was one JSON file in `$RUNNING_PAGE_DATA_DIR/workouts/` and the files
did not say whose run it was: they all belong to the running_page owner, the athlete in
`RUNNING_PAGE_ALLOWED_ATHLETE_IDS` (pass `--athlete-id` when that lists more than one). The owner
is bound to their invite name from `COACHW_INVITES` (pass `--invite-name` when it lists more than
one), so only that invite can reach the runs through the API afterwards. Each file
is validated with the same model as an upload and merged by id exactly like one, so a second run
reports everything `unchanged`. Files are only read, never moved or deleted; keep them until the
export has been checked against them. Prints counts only, never coordinates.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from pydantic import ValidationError

from coachw.api.invites import InviteBook
from coachw.api.running_page import Workout
from coachw.db.database import Database
from coachw.session import parse_athlete_id
from coachw.workouts.store import WorkoutStore, WrongInvite

BATCH = 50


def read_workouts(data_dir: Path) -> tuple[list[dict], list[str]]:
    """(valid HAE workouts, names of files that are not) from `data_dir/workouts/*.json`."""
    folder = data_dir / "workouts"
    if not folder.is_dir():
        raise FileNotFoundError(f"{folder} does not exist")
    valid, invalid = [], []
    for path in sorted(folder.glob("*.json")):
        try:
            workout = Workout.model_validate_json(path.read_text(encoding="utf-8"))
        except (ValidationError, UnicodeDecodeError):
            invalid.append(path.name)
            continue
        valid.append(workout.model_dump(mode="json", exclude_none=True))
    return valid, invalid


def owner(athlete_id: str, env_allowed: str) -> str:
    if athlete_id:
        return parse_athlete_id(athlete_id)
    allowed = [a.strip() for a in env_allowed.split(",") if a.strip()]
    if len(allowed) != 1:
        raise ValueError(
            "pass --athlete-id: RUNNING_PAGE_ALLOWED_ATHLETE_IDS must name exactly one athlete"
        )
    return parse_athlete_id(allowed[0])


def invite_name(name: str, env_invites: str) -> str:
    """The owner's invite name: `--invite-name`, else the only name in COACHW_INVITES."""
    if name.strip():
        return name.strip()
    names = InviteBook.parse(env_invites).names()
    if len(names) != 1:
        raise ValueError("pass --invite-name: COACHW_INVITES must name exactly one invite")
    return names.pop()


def run(data_dir: Path, athlete_id: str, invite: str, store: WorkoutStore | None) -> dict[str, int]:
    workouts, invalid = read_workouts(data_dir)
    counts = {"files": len(workouts) + len(invalid), "invalid": len(invalid)}
    totals = {"created": 0, "updated": 0, "unchanged": 0}
    if store is not None:
        store.bind(athlete_id, invite)  # also claims a row created before invites were bound
        for i in range(0, len(workouts), BATCH):
            for key, n in store.merge(athlete_id, invite, workouts[i : i + BATCH]).items():
                totals[key] += n
    return counts | totals | {"valid": len(workouts)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data-dir", default=os.environ.get("RUNNING_PAGE_DATA_DIR", ""))
    p.add_argument("--athlete-id", default="")
    p.add_argument("--invite-name", default="", help="the owner's name in COACHW_INVITES")
    p.add_argument("--database-url", default=os.environ.get("COACHW_DATABASE_URL", ""))
    p.add_argument("--dry-run", action="store_true", help="validate the files, write nothing")
    args = p.parse_args(argv)
    if not args.data_dir:
        p.error("set RUNNING_PAGE_DATA_DIR or pass --data-dir")
    try:
        athlete = owner(args.athlete_id, os.environ.get("RUNNING_PAGE_ALLOWED_ATHLETE_IDS", ""))
        invite = invite_name(args.invite_name, os.environ.get("COACHW_INVITES", ""))
    except ValueError as e:
        p.error(str(e))
    if args.dry_run:
        print(json.dumps(run(Path(args.data_dir), athlete, invite, None)))
        return 0
    if not args.database_url:
        p.error("set COACHW_DATABASE_URL or pass --database-url")
    db = Database(args.database_url).open()
    try:
        db.migrate()
        try:
            counts = run(Path(args.data_dir), athlete, invite, WorkoutStore(db))
        except WrongInvite:
            p.error("this athlete is already bound to another invite")
    finally:
        db.close()
    print(json.dumps(counts))
    return 1 if counts["invalid"] else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())
