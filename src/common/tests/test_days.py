from datetime import UTC, date, datetime, timedelta

from rumi_common.days import edition_window


def test_an_edition_runs_from_930_eastern_the_day_before_to_930_on_the_day():
    start, end = edition_window(date(2026, 12, 3))
    assert start == datetime(2026, 12, 2, 14, 30, tzinfo=UTC)  # 9:30 am EST is 14:30 UTC
    assert end == datetime(2026, 12, 3, 14, 30, tzinfo=UTC)


def test_editions_follow_on_without_a_gap():
    assert edition_window(date(2026, 12, 3))[1] == edition_window(date(2026, 12, 4))[0]


def test_an_edition_lasts_25_hours_when_the_clocks_go_back():
    start, end = edition_window(date(2026, 11, 1))  # clocks went back at 2 am on Sunday 11/01
    assert end - start == timedelta(hours=25)
    assert start == datetime(2026, 10, 31, 13, 30, tzinfo=UTC)  # 9:30 am EDT
    assert end == datetime(2026, 11, 1, 14, 30, tzinfo=UTC)  # 9:30 am EST


def test_an_edition_lasts_23_hours_when_the_clocks_go_forward():
    start, end = edition_window(date(2027, 3, 14))  # clocks go forward at 2 am on Sunday 3/14
    assert end - start == timedelta(hours=23)
    assert end == datetime(2027, 3, 14, 13, 30, tzinfo=UTC)  # 9:30 am EDT
