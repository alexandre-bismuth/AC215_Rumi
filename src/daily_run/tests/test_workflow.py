"""The workflow's schedule follows the edition's hour (RUN_TIME), the one place it is set."""

import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from rumi_common.days import EASTERN, RUN_TIME

WORKFLOW = Path(__file__).parents[3] / ".github" / "workflows" / "daily-run.yml"


def test_the_schedule_starts_3_minutes_after_the_editions_window_closes():
    ((minute, hour),) = re.findall(r'cron: "(\d+) (\d+) \* \* \*"', WORKFLOW.read_text())
    # GitHub's cron is in UTC; it is set for Eastern winter time.
    start = datetime.combine(date(2026, 12, 3), RUN_TIME, EASTERN) + timedelta(minutes=3)
    assert (int(hour), int(minute)) == (start.astimezone(UTC).hour, start.astimezone(UTC).minute)
