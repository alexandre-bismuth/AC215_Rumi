"""The workflow's schedule follows RUN_TIME (rumi_common/days.py), the one place the hour is set,
in winter and in summer: GitHub's cron is in UTC, Eastern time isn't."""

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from rumi_common.days import EASTERN, RUN_TIME

WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "daily-run.yml"


def starts_eastern(day: date) -> list[datetime]:
    """When the schedule starts on that day, in Eastern time."""
    ((minute, hours),) = re.findall(r'cron: "(\d+) ([\d,]+) \* \* \*"', WORKFLOW.read_text())
    return sorted(
        datetime.combine(day, datetime.min.time(), UTC)
        .replace(hour=int(hour), minute=int(minute))
        .astimezone(EASTERN)
        for hour in hours.split(",")
    )


@pytest.mark.parametrize("day", [date(2026, 12, 14), date(2027, 6, 14)], ids=["winter", "summer"])
def test_a_start_follows_run_time_within_minutes_and_a_later_one_can_recover(day):
    run_time = datetime.combine(day, RUN_TIME, EASTERN)
    after = [start for start in starts_eastern(day) if start >= run_time]
    assert after[0] - run_time <= timedelta(minutes=5)  # the edition, as soon as its window closes
    assert after[-1] - run_time >= timedelta(hours=2)  # a later start, if that one is missed
