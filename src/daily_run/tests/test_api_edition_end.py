"""The API's edition boundary (src/api/ranking.py, which copies it because the API doesn't depend on
rumi_common) is the daily run's: each edition ends at the same moment, every day for two years."""

import importlib.util
from datetime import date, timedelta
from pathlib import Path

from rumi_common.days import edition_window

# ranking.py imports only the standard library, so it loads here without the API's packages.
spec = importlib.util.spec_from_file_location(
    "ranking", Path(__file__).parents[2] / "api" / "ranking.py"
)
ranking = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ranking)


def test_the_api_ends_each_edition_when_the_daily_run_does():
    days = [date(2026, 1, 1) + timedelta(days=n) for n in range(2 * 365)]  # clock changes included
    assert [ranking.edition_end(d) for d in days] == [edition_window(d)[1] for d in days]
