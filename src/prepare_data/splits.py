"""Split the cleaned ratings into train, val and test, by user and by time.

- Evaluation users have ≥10 👍 before the cutoff and ≥1 👍 and ≥1 👎 after it. A hash of the user
  id puts each in val or test. Profile: their latest ≤15 👍 before the cutoff. Rows: their ratings
  after it. They never train.
- Every other user can train, with ratings from before the cutoff only. Profile: their first 15 👍.
  Rows: their ratings after the last of those. They are kept only if their rows hold a 👍 and a 👎,
  since training pairs each 👍 with a 👎 of the same user.

check() verifies these rules on the output, so every run proves them on the real data too.
"""

import hashlib

import pandas as pd

CUTOFF = pd.Timestamp("2024-09-01")
EVAL_MIN_UP = 10  # 👍 before the cutoff, for an evaluation user
PROFILE_SIZE = 15  # papers per profile: the Gemini budget's cap; most evaluation users reach it


def user_hash(user_id: str) -> int:
    """A fixed number per user. Python's hash() of a string changes between runs; SHA-256 doesn't."""
    return int(hashlib.sha256(user_id.encode()).hexdigest(), 16)


def eval_split(user_id: str) -> str:
    return "val" if user_hash(user_id) % 2 == 0 else "test"


def split(ratings: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(profiles, rows) from load_ratings()'s output.

    profiles: the papers each profile is written from (user_id, split, arxiv_id, rated_at).
    rows: the ratings to train or evaluate on (user_id, split, arxiv_id, label, rated_at).
    """
    # Sorted by user, time, then paper id, so neither ties nor the input order change the result.
    r = ratings.sort_values(["user_id", "rated_at", "arxiv_id"]).reset_index(drop=True)
    up = r["label"] == 1
    before = r["rated_at"] < CUTOFF
    user = r["user_id"]
    is_eval = (
        (up & before).groupby(user).transform("sum").ge(EVAL_MIN_UP)
        & (up & ~before).groupby(user).transform("sum").ge(1)
        & (~up & ~before).groupby(user).transform("sum").ge(1)
    )

    # Evaluation users: the latest 👍 before the cutoff, then everything after it.
    eval_profiles = r[is_eval & up & before].groupby("user_id").tail(PROFILE_SIZE)
    eval_rows = r[is_eval & ~before]

    # Training users: before the cutoff only, cut right after their 15th 👍.
    train = r[~is_eval & before]
    train_up = train["label"] == 1
    ups_so_far = train_up.groupby(train["user_id"]).cumsum()
    cut_time = train[train_up & ups_so_far.eq(PROFILE_SIZE)].set_index("user_id")["rated_at"]
    # Each row's cut time; NaT for users with fewer than 15 👍. reindex (not map) keeps it a time
    # even when there is no training user at all.
    cut = cut_time.reindex(train["user_id"]).set_axis(train.index)
    train_profiles = train[train_up & ups_so_far.le(PROFILE_SIZE) & cut.notna()]
    train_rows = train[train["rated_at"] > cut]
    labels = train_rows.groupby("user_id")["label"].agg(["min", "max"])
    keep = labels.index[(labels["min"] == 0) & (labels["max"] == 1)]
    train_profiles = train_profiles[train_profiles["user_id"].isin(keep)]
    train_rows = train_rows[train_rows["user_id"].isin(keep)]

    eval_splits = {u: eval_split(u) for u in eval_rows["user_id"].unique()}
    profiles = pd.concat(
        [
            eval_profiles.assign(split=eval_profiles["user_id"].map(eval_splits)),
            train_profiles.assign(split="train"),
        ]
    )
    rows = pd.concat(
        [
            eval_rows.assign(split=eval_rows["user_id"].map(eval_splits)),
            train_rows.assign(split="train"),
        ]
    )
    profiles = profiles[["user_id", "split", "arxiv_id", "rated_at"]].reset_index(drop=True)
    rows = rows[["user_id", "split", "arxiv_id", "label", "rated_at"]].reset_index(drop=True)
    return profiles, rows


def check(profiles: pd.DataFrame, rows: pd.DataFrame) -> None:
    """Raise ValueError if the split breaks one of the rules above."""
    if (pd.concat([profiles, rows]).groupby("user_id")["split"].nunique() > 1).any():
        raise ValueError("a user is in more than one split")
    if set(profiles["user_id"]) != set(rows["user_id"]):
        raise ValueError("a user has a profile but no rows, or rows but no profile")
    leaked = profiles.merge(rows, on=["user_id", "arxiv_id"])
    if len(leaked):
        raise ValueError(f"{len(leaked)} profile papers are also rows")
    last_profile = profiles.groupby("user_id")["rated_at"].max()
    first_row = rows.groupby("user_id")["rated_at"].min()
    if not (last_profile < first_row[last_profile.index]).all():
        raise ValueError("a profile paper is not older than every row of its user")
    is_train = rows["split"] == "train"
    if (rows.loc[is_train, "rated_at"] >= CUTOFF).any():
        raise ValueError("a training row is not before the cutoff")
    if (rows.loc[~is_train, "rated_at"] < CUTOFF).any():
        raise ValueError("an evaluation row is not after the cutoff")
    labels = rows.groupby("user_id")["label"].agg(["min", "max"])
    if not ((labels["min"] == 0) & (labels["max"] == 1)).all():
        raise ValueError("a user's rows lack a 👍 or a 👎")
    size = profiles.groupby("user_id").size()
    train_users = profiles.loc[profiles["split"] == "train", "user_id"].unique()
    is_train_user = size.index.isin(train_users)
    if not (size[is_train_user] == PROFILE_SIZE).all():
        raise ValueError(f"a training profile doesn't have {PROFILE_SIZE} papers")
    if not size[~is_train_user].between(EVAL_MIN_UP, PROFILE_SIZE).all():
        raise ValueError(
            f"an evaluation profile doesn't have {EVAL_MIN_UP} to {PROFILE_SIZE} papers"
        )


def sample(
    profiles: pd.DataFrame, rows: pd.DataFrame, eval_users: int, train_users: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """A small snapshot: the evaluation and training users with the lowest hashes."""
    users = rows.drop_duplicates("user_id")[["user_id", "split"]]
    users = users.assign(order=users["user_id"].map(user_hash)).sort_values("order")
    is_train = users["split"] == "train"
    chosen = pd.concat([users[~is_train].head(eval_users), users[is_train].head(train_users)])
    keep = chosen["user_id"]
    return (
        profiles[profiles["user_id"].isin(keep)].reset_index(drop=True),
        rows[rows["user_id"].isin(keep)].reset_index(drop=True),
    )
