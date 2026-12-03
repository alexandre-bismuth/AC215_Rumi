"""What a day is, for every step that reads one from the outside world (RUMI_DAY).

RUMI_DAY_KIND, one setting for every step, says which:
- "utc" (the default): a calendar day in UTC, midnight to midnight. The example day and the
  benchmark days were made this way, and a missing setting keeps meaning it.
- "edition": what arrived between two daily runs, from RUN_TIME Eastern on the day before to
  RUN_TIME on the day, named by the later date. The daily run's jobs set it.

RUN_TIME is the one place the run's hour is set: the daily run's schedule follows it, and a test
checks they agree. Eastern time follows daylight saving, so an edition lasts 23 or 25 hours on
the days the clocks change.
"""

import os
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
RUN_TIME = time(8, 0)  # when the daily run starts, Eastern time
DAY_KINDS = ("utc", "edition")


def day_kind() -> str:
    """RUMI_DAY_KIND: "utc" when it is unset or empty, else "edition"."""
    kind = os.environ.get("RUMI_DAY_KIND") or "utc"
    if kind not in DAY_KINDS:
        raise SystemExit(f"RUMI_DAY_KIND must be one of {DAY_KINDS}, not {kind!r}")
    return kind


def day_window(day: date) -> tuple[datetime, datetime]:
    """The day's [start, end) in UTC, as RUMI_DAY_KIND says."""
    if day_kind() == "edition":
        return edition_window(day)
    start = datetime.combine(day, time(), UTC)
    return start, start + timedelta(days=1)


def edition_window(day: date) -> tuple[datetime, datetime]:
    """The edition's [start, end): RUN_TIME Eastern on the day before, to RUN_TIME on day.

    In UTC, so that end - start is the real duration (Python subtracts two times of the same
    zone as wall-clock times, which would hide the clock change).
    """
    start = datetime.combine(day - timedelta(days=1), RUN_TIME, EASTERN)
    return start.astimezone(UTC), datetime.combine(day, RUN_TIME, EASTERN).astimezone(UTC)
