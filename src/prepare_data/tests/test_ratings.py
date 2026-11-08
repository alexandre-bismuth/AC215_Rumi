import pandas as pd
import pytest
from ratings import load_ratings

HEADER = "arxiv_id,user_id,rating,time\n"


def csv(tmp_path, rows: str):
    path = tmp_path / "rated_papers.csv"
    path.write_text(HEADER + rows)
    return path


def test_ids_stay_text_even_when_they_look_like_numbers(tmp_path):
    ratings, _ = load_ratings(csv(tmp_path, "2410.10000,7,1,2024-01-01 10:00:00\n"))
    assert ratings["arxiv_id"].tolist() == ["2410.10000"]  # not 2410.1
    assert ratings["user_id"].tolist() == ["7"]


def test_version_suffixes_are_dropped(tmp_path):
    ratings, _ = load_ratings(csv(tmp_path, "2410.01234v2,7,1,2024-01-01 10:00:00\n"))
    assert ratings["arxiv_id"].tolist() == ["2410.01234"]


def test_rows_without_time_or_with_a_bad_id_are_dropped_and_counted(tmp_path):
    rows = (
        "2410.01234,7,1,2024-01-01 10:00:00\n"
        "2410.01235,7,1,\n"  # no time
        "1210.5670.pdf,7,1,2024-01-01 10:00:00\n"  # malformed id
        "hep-th/9901001,7,-1,2024-01-01 10:00:00\n"  # old style: valid
    )
    ratings, stats = load_ratings(csv(tmp_path, rows))
    assert ratings["arxiv_id"].tolist() == ["2410.01234", "hep-th/9901001"]
    assert stats == {
        "rows_read": 4,
        "dropped_no_time": 1,
        "dropped_bad_id": 1,
        "rows_kept": 2,
        "users": 1,
        "papers": 2,
    }


def test_thumbs_up_is_1_and_thumbs_down_is_0(tmp_path):
    rows = "2410.01234,7,1,2024-01-01 10:00:00\n2410.01235,7,-1,2024-01-01 10:01:00\n"
    ratings, _ = load_ratings(csv(tmp_path, rows))
    assert ratings["label"].tolist() == [1, 0]


def test_both_time_formats_are_parsed(tmp_path):
    rows = "2410.01234,7,1,2024-01-01 10:00:00\n2410.01235,7,1,2024-01-01 10:00:00.250000\n"
    ratings, _ = load_ratings(csv(tmp_path, rows))
    assert ratings["rated_at"].tolist() == [
        pd.Timestamp("2024-01-01 10:00:00"),
        pd.Timestamp("2024-01-01 10:00:00.25"),
    ]


def test_a_repeated_user_paper_pair_fails_loudly(tmp_path):
    rows = "2410.01234,7,1,2024-01-01 10:00:00\n2410.01234v2,7,-1,2024-02-01 10:00:00\n"
    with pytest.raises(ValueError, match="repeat"):
        load_ratings(csv(tmp_path, rows))


def test_an_unknown_rating_fails_loudly(tmp_path):
    with pytest.raises(ValueError, match="unexpected ratings"):
        load_ratings(csv(tmp_path, "2410.01234,7,0,2024-01-01 10:00:00\n"))
