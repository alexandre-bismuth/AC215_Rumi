from datetime import UTC, date, datetime, timedelta

import pytest
from rumi_common.days import day_kind, day_window, edition_window


def test_an_edition_runs_from_8_am_eastern_the_day_before_to_8_am_on_the_day():
    start, end = edition_window(date(2026, 12, 3))
    assert start == datetime(2026, 12, 2, 13, 0, tzinfo=UTC)  # 8:00 am EST is 13:00 UTC
    assert end == datetime(2026, 12, 3, 13, 0, tzinfo=UTC)


def test_editions_follow_on_without_a_gap():
    assert edition_window(date(2026, 12, 3))[1] == edition_window(date(2026, 12, 4))[0]


def test_an_edition_lasts_25_hours_when_the_clocks_go_back():
    start, end = edition_window(date(2026, 11, 1))  # clocks went back at 2 am on Sunday 11/01
    assert end - start == timedelta(hours=25)
    assert start == datetime(2026, 10, 31, 12, 0, tzinfo=UTC)  # 8:00 am EDT
    assert end == datetime(2026, 11, 1, 13, 0, tzinfo=UTC)  # 8:00 am EST


def test_an_edition_lasts_23_hours_when_the_clocks_go_forward():
    start, end = edition_window(date(2027, 3, 14))  # clocks go forward at 2 am on Sunday 3/14
    assert end - start == timedelta(hours=23)
    assert end == datetime(2027, 3, 14, 12, 0, tzinfo=UTC)  # 8:00 am EDT


def test_a_day_is_a_utc_day_unless_the_setting_says_edition(monkeypatch):
    monkeypatch.delenv("RUMI_DAY_KIND", raising=False)
    assert day_window(date(2026, 10, 9)) == (
        datetime(2026, 10, 9, tzinfo=UTC),
        datetime(2026, 10, 10, tzinfo=UTC),
    )
    monkeypatch.setenv("RUMI_DAY_KIND", "edition")
    assert day_window(date(2026, 10, 9)) == edition_window(date(2026, 10, 9))


def test_an_unknown_kind_of_day_stops_the_step(monkeypatch):
    monkeypatch.setenv("RUMI_DAY_KIND", "submission")
    with pytest.raises(SystemExit, match="RUMI_DAY_KIND"):
        day_kind()
