import pandas as pd
import pytest
from splits import check, eval_split, sample, split, user_hash

BEFORE = pd.Timestamp("2024-01-01")  # before the 2024-09-01 cutoff
AFTER = pd.Timestamp("2024-10-01")


def days(start, labels):
    """One rating a day from start, with these labels (1 = 👍, 0 = 👎)."""
    return [(label, start + pd.Timedelta(days=i)) for i, label in enumerate(labels)]


def ratings(*users):
    """Ratings as load_ratings() returns them; each of a user's ratings is a different paper."""
    rows = [
        {"user_id": user_id, "arxiv_id": f"{user_id}.{i:05d}", "label": label, "rated_at": when}
        for user_id, rated in users
        for i, (label, when) in enumerate(rated)
    ]
    return pd.DataFrame(rows)


def papers(user_id, numbers):
    return [f"{user_id}.{i:05d}" for i in numbers]


# 12 👍 before the cutoff, a 👍 and a 👎 after it: an evaluation user.
EVAL = ("eval", days(BEFORE, [1] * 12) + days(AFTER, [1, 0]))
# 16 👍 and a 👎 before the cutoff; no 👎 after it, so not an evaluation user.
TRAIN = ("train", days(BEFORE, [1] * 15 + [1, 0]) + days(AFTER, [1]))
NO_DOWN = ("no-down", days(BEFORE, [1] * 16))  # nothing to pair a 👍 with
FEW_UP = ("few-up", days(BEFORE, [1] * 14 + [0]))  # fewer than 15 👍
ONE_DAY = (
    "one-day",
    [(lab, BEFORE + pd.Timedelta(seconds=i)) for i, lab in enumerate([1] * 15 + [0, 1])],
)


def test_an_evaluation_user_keeps_their_latest_15_up_before_the_cutoff():
    many = ("eval20", days(BEFORE, [1] * 20) + days(AFTER, [0, 1]))
    profiles, rows = split(ratings(many))
    assert set(profiles["split"]) == set(rows["split"]) == {eval_split("eval20")}
    assert profiles["arxiv_id"].tolist() == papers("eval20", range(5, 20))
    assert rows["arxiv_id"].tolist() == papers("eval20", [20, 21])


def test_a_training_user_is_cut_after_their_15th_up():
    profiles, rows = split(ratings(TRAIN))
    assert set(profiles["split"]) == set(rows["split"]) == {"train"}
    assert profiles["arxiv_id"].tolist() == papers("train", range(15))
    assert rows["arxiv_id"].tolist() == papers("train", [15, 16])  # not the one after the cutoff
    assert rows["label"].tolist() == [1, 0]


def test_users_without_a_down_row_or_15_up_dont_train():
    profiles, rows = split(ratings(TRAIN, NO_DOWN, FEW_UP))
    assert set(profiles["user_id"]) == set(rows["user_id"]) == {"train"}


def test_one_day_users_train_in_timestamp_order():
    _, rows = split(ratings(ONE_DAY))
    assert set(rows["split"]) == {"train"}
    assert rows["arxiv_id"].tolist() == papers("one-day", [15, 16])


def test_val_and_test_come_from_a_fixed_hash_of_the_user_id():
    # Pinned: these must not change between runs or machines.
    assert [eval_split(u) for u in ["7318", "1", "8775", "14542"]] == ["test", "test", "val", "val"]
    share_val = sum(eval_split(str(i)) == "val" for i in range(2000)) / 2000
    assert 0.45 < share_val < 0.55


def test_the_input_order_doesnt_change_the_split():
    data = ratings(EVAL, TRAIN, NO_DOWN, FEW_UP, ONE_DAY)
    first = split(data)
    shuffled = split(data.sample(frac=1, random_state=0))
    pd.testing.assert_frame_equal(first[0], shuffled[0])
    pd.testing.assert_frame_equal(first[1], shuffled[1])


def test_check_passes_on_a_split_and_catches_each_kind_of_leak():
    profiles, rows = split(ratings(EVAL, TRAIN, ONE_DAY))
    check(profiles, rows)

    a_profile_paper = profiles[profiles["split"] == "train"].head(1).assign(label=1)
    with pytest.raises(ValueError, match="also rows"):
        check(profiles, pd.concat([rows, a_profile_paper]))

    late = rows.copy()
    late.loc[late["split"] == "train", "rated_at"] = AFTER
    with pytest.raises(ValueError, match="training row is not before the cutoff"):
        check(profiles, late)

    moved = rows.copy()
    moved.loc[moved["user_id"] == "train", "split"] = "val"
    with pytest.raises(ValueError, match="more than one split"):
        check(profiles, moved)


def test_sample_takes_the_lowest_hashes_of_each_group():
    evals = [(f"e{i}", days(BEFORE, [1] * 10) + days(AFTER, [1, 0])) for i in range(6)]
    trains = [(f"t{i}", days(BEFORE, [1] * 15 + [1, 0])) for i in range(6)]
    profiles, rows = split(ratings(*evals, *trains))
    p, r = sample(profiles, rows, eval_users=2, train_users=3)
    chosen = r.drop_duplicates("user_id").set_index("user_id")["split"]
    assert set(chosen[chosen != "train"].index) == set(
        sorted([u for u, _ in evals], key=user_hash)[:2]
    )
    assert set(chosen[chosen == "train"].index) == set(
        sorted([u for u, _ in trains], key=user_hash)[:3]
    )
    assert set(p["user_id"]) == set(r["user_id"])
    check(p, r)
