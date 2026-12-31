"""Apply database migrations: `python -m coachw.db.migrate [--database-url URL]`.

The API also does this on every start; this entry point is for a manual run (before a deploy,
or to check that the database is reachable). Safe to repeat.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

import psycopg

from coachw.db.database import migrate


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--database-url",
        default=os.environ.get("COACHW_DATABASE_URL", ""),
        help="PostgreSQL URL (default: $COACHW_DATABASE_URL)",
    )
    args = p.parse_args(argv)
    if not args.database_url:
        p.error("set COACHW_DATABASE_URL or pass --database-url")
    with psycopg.connect(args.database_url) as conn:
        applied = migrate(conn)
    print(f"applied: {', '.join(applied)}" if applied else "database is up to date")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    sys.exit(main())
