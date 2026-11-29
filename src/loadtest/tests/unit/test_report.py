import csv

import pytest
import report

HEADER = ["Type", "Name", "Request Count", "Failure Count", "Average Response Time", "50%", "95%",
          "99%", "Requests/s"]  # fmt: skip
ROWS = [
    ["GET", "/digest", "100", "0", "50", "40", "90", "120", "3.3"],
    ["GET", "/items/{id}", "100", "1", "20", "15", "40", "60", "3.3"],
    ["POST", "/feedback", "50", "0", "10", "8", "20", "30", "1.7"],
    ["POST", "/search", "150", "0", "300", "250", "600", "900", "5.0"],
    ["", "Aggregated", "400", "1", "120", "60", "500", "800", "13.3"],
]


@pytest.fixture
def stats_file(tmp_path):
    path = tmp_path / "run_stats.csv"
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([HEADER, *ROWS])
    return path


def test_the_aggregated_row_is_left_out(stats_file):
    assert set(report.read_stats(stats_file)) == {"/digest", "/items/{id}", "/feedback", "/search"}


def test_the_table_has_a_row_per_route(stats_file):
    text = report.table(report.read_stats(stats_file))
    assert "| `POST /search` | 150 | 0 | 250 | 600 | 900 | 5.0 |" in text
    assert "Aggregated" not in text


def test_the_typical_day_uses_each_routes_mean_time(stats_file):
    day = report.typical_day(report.read_stats(stats_file))
    # 2 front pages × 0.05 s + 4 papers × 0.02 s + 3 votes × 0.01 s + 2 searches × 0.3 s
    assert day.api_seconds == pytest.approx(2 * 0.05 + 4 * 0.02 + 3 * 0.01 + 2 * 0.3)
    assert (day.requests, day.embeddings, day.page_views) == (11, 2, 6)
    assert day.frontend_seconds == pytest.approx(2 * 0.05 + 4 * 0.02)


def test_main_prints_the_table_and_the_cost(stats_file, capsys, monkeypatch):
    monkeypatch.setattr("sys.argv", ["report.py", str(stats_file), "--users", "50"])
    report.main()
    out = capsys.readouterr().out
    assert "| `GET /digest` |" in out and "total" in out and "50 users" in out


def test_a_search_only_run_prints_no_cost(tmp_path, capsys, monkeypatch):
    path = tmp_path / "search_stats.csv"
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([HEADER, ROWS[3], ROWS[4]])
    monkeypatch.setattr("sys.argv", ["report.py", str(path)])
    report.main()
    out = capsys.readouterr().out
    assert "| `POST /search` |" in out and "No cost" in out and "total" not in out
