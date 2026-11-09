"""Load Scholar Inbox's rated_papers.csv (columns arxiv_id, user_id, rating, time) and clean it."""

from pathlib import Path

import pandas as pd

# arXiv's two id formats: new style (2410.01234; 4 digits after the dot before 2015, 5 since) and
# old style, before April 2007 (hep-th/9901001, math.AG/0601001).
VALID_ID = r"\d{4}\.\d{4,5}|[a-z\-]+(\.[A-Z]{2})?/\d{7}"
VERSION = r"v\d+$"  # e.g. the "v2" in 2410.01234v2


def load_ratings(path: Path) -> tuple[pd.DataFrame, dict]:
    """The ratings as (user_id, arxiv_id, label, rated_at), plus counts of what was dropped and why.

    label is 1 for 👍 and 0 for 👎; rated_at has no time zone (the source gives none).
    """
    # Every column as text: a file holding only new-style ids would otherwise be read as
    # numbers, turning 2410.10000 into 2410.1. Empty cells stay "" instead of becoming NaN.
    raw = pd.read_csv(path, dtype=str, keep_default_na=False)
    arxiv_id = raw["arxiv_id"].str.replace(VERSION, "", regex=True)

    no_time = raw["time"] == ""  # can't be placed before or after the cutoff
    bad_id = ~arxiv_id.str.fullmatch(VALID_ID)  # e.g. "1210.5670.pdf": we won't guess its id
    keep = ~no_time & ~bad_id
    rows = raw[keep].assign(arxiv_id=arxiv_id[keep])

    if not rows["rating"].isin(["1", "-1"]).all():
        raise ValueError(f"unexpected ratings: {sorted(set(rows['rating']) - {'1', '-1'})}")
    # Duplicates must go before splitting, or one rating could be both in a profile and in its
    # rows. The source has no repeated (user, paper) pair, so we fail loudly rather than
    # silently pick one if a new version of the data adds some.
    repeated = rows.duplicated(["user_id", "arxiv_id"], keep=False)
    if repeated.any():
        raise ValueError(f"{repeated.sum()} rows repeat a (user, paper) pair")

    ratings = pd.DataFrame(
        {
            "user_id": rows["user_id"],
            "arxiv_id": rows["arxiv_id"],
            "label": (rows["rating"] == "1").astype(int),
            # Two formats in the file: with microseconds (most rows) and without.
            "rated_at": pd.to_datetime(rows["time"], format="mixed"),
        }
    ).reset_index(drop=True)
    stats = {
        "rows_read": len(raw),
        "dropped_no_time": int(no_time.sum()),
        "dropped_bad_id": int((bad_id & ~no_time).sum()),
        "rows_kept": len(ratings),
        "users": ratings["user_id"].nunique(),
        "papers": ratings["arxiv_id"].nunique(),
    }
    return ratings, stats
