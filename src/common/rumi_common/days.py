"""What a day is: one edition, what arrived between two daily runs at 9:30 am Eastern.

The edition of 2026-12-03 is what arrived from 9:30 am Eastern on 12/02 to 9:30 am Eastern on
12/03, named by the later date. Eastern time follows daylight saving, so an edition lasts 23 or
25 hours on the days the clocks change.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
RUN_TIME = time(9, 30)  # when the daily run starts, Eastern time


def edition_window(day: date) -> tuple[datetime, datetime]:
    """The edition's [start, end): 9:30 am Eastern on the day before, to 9:30 am Eastern on day.

    In UTC, so that end - start is the real duration (Python subtracts two times of the same
    zone as wall-clock times, which would hide the clock change).
    """
    start = datetime.combine(day - timedelta(days=1), RUN_TIME, EASTERN)
    return start.astimezone(UTC), datetime.combine(day, RUN_TIME, EASTERN).astimezone(UTC)
