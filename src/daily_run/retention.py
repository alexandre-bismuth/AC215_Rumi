"""retention: deletes the passages (chunks) of the editions older than 21 days.

Reads and writes: Postgres, the chunks of items whose day is 21 days or more before RUMI_DAY;
                  plus a run manifest

The newest day in the database always keeps its passages, whatever its age: the front page
shows it, and its search must keep working until a newer day is loaded.

Everything else stays: the items themselves, their figures, posts and links, and the bucket's
files, so an old item keeps its page and a day can be indexed again. Without its passages, an
old item has no chat, no related papers and no search by meaning.

The cut is counted from RUMI_DAY, not from today, so re-running a day deletes the same rows.
A day after today (Eastern) is refused: a mistyped day would delete passages still in use.
"""

import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg
from rumi_common.days import EASTERN
from rumi_common.manifest import Run

log = logging.getLogger("retention")

KEEP_DAYS = 21  # the editions RUMI_DAY-20 to RUMI_DAY keep their passages
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
# The password is a file, mounted at /secrets (as index and load_posts).
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, password=Path(PASSWORD_FILE).read_text().strip())


def today() -> date:
    return datetime.now(EASTERN).date()


def run_day(day: date) -> int:
    """Delete the chunks of the items of days before day - 20, except the newest day's. Returns
    how many were deleted."""
    if day > today():
        raise SystemExit(f"{day} is after today ({today()}, Eastern): nothing deleted")
    oldest_kept = day - timedelta(days=KEEP_DAYS - 1)
    run = Run("retention", params={"day": day.isoformat(), "keep_days": KEEP_DAYS,
                                   "oldest_kept": oldest_kept.isoformat()})  # fmt: skip
    with connect() as conn:
        # A database index never ran on has no chunks: nothing to delete.
        if conn.execute("SELECT to_regclass('chunks')").fetchone()[0] is None:
            deleted = 0
        else:
            deleted = conn.execute(
                "DELETE FROM chunks WHERE item_id IN (SELECT item_id FROM items"
                " WHERE day < %s AND day < (SELECT max(day) FROM items))",
                (oldest_kept,),
            ).rowcount
    run.outputs.append({"table": "chunks", "deleted": deleted})
    log.info("deleted %d chunks of days before %s; wrote %s", deleted, oldest_kept, run.save())
    return deleted


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the edition being run
