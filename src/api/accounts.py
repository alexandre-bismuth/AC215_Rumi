"""The accounts tables: users, their profiles and their 👍/👎, in the index's Postgres.

The API creates them when it starts (main.py), because `make app` doesn't run index, which
creates items and chunks. IF NOT EXISTS: a restart keeps the tables and their rows.
The columns are described in README.md (Accounts tables). The app's routes read and write them
with the functions below.
"""

import psycopg
import search
from models import Feedback, Profile, User

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per account. The email comes from the sign-in provider (Google or GitHub).
CREATE TABLE IF NOT EXISTS users (
    user_id    text PRIMARY KEY,               -- the Firebase uid
    email      text NOT NULL UNIQUE,           -- one account per email
    created_at timestamptz NOT NULL DEFAULT now()
);

-- What the user told us at onboarding (models.Profile), and its vector.
CREATE TABLE IF NOT EXISTS profiles (
    user_id         text PRIMARY KEY REFERENCES users ON DELETE CASCADE,
    interests       text NOT NULL CHECK (char_length(interests) BETWEEN 1 AND 2000),
    weekly_email    boolean NOT NULL DEFAULT true,
    timezone        text NOT NULL DEFAULT 'UTC',    -- IANA name, e.g. "America/New_York"
    last_email_at   timestamptz,                    -- when the last weekly email was sent
    -- The interests embedded (1024 numbers, as chunks.embedding), and the model revision that
    -- did it: once the model is retrained, a vector from another revision is stale.
    embedding       vector(1024),
    embedding_model text,
    CHECK ((embedding IS NULL) = (embedding_model IS NULL)),  -- a vector always says its model
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

-- Each user's latest 👍/👎 on each paper: the ranking model's training labels.
CREATE TABLE IF NOT EXISTS feedback (
    user_id  text NOT NULL REFERENCES users ON DELETE CASCADE,
    -- "arxiv:2610.13672". No foreign key to items: index deletes and reloads a day's items, and
    -- "Must see" papers may not be in items.
    item_id  text NOT NULL,
    vote     text NOT NULL CHECK (vote IN ('up', 'down')),
    score    real,                                  -- the paper's ranking score when shown
    comment  text CHECK (char_length(comment) <= 1000),
    voted_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, item_id)                  -- a new vote replaces the old one
);
"""


# A user's row, made by their first write. Later writes keep its email current: the provider's
# email can change.
ADD_USER = """
INSERT INTO users (user_id, email) VALUES (%s, %s)
ON CONFLICT (user_id) DO UPDATE SET email = excluded.email WHERE users.email <> excluded.email
"""

# Saving again replaces the profile. In DO UPDATE, profiles is the saved row and excluded the new
# one. New interests make a stored vector stale: it is cleared with its model (the CHECK keeps
# them together). A new time zone or email choice keeps it.
SAVE_PROFILE = """
INSERT INTO profiles (user_id, interests, weekly_email, timezone)
VALUES (%(user_id)s, %(interests)s, %(weekly_email)s, %(timezone)s)
ON CONFLICT (user_id) DO UPDATE
SET interests = excluded.interests, weekly_email = excluded.weekly_email,
    timezone = excluded.timezone, updated_at = now(),
    embedding = CASE WHEN profiles.interests = excluded.interests THEN profiles.embedding END,
    embedding_model = CASE WHEN profiles.interests = excluded.interests
                           THEN profiles.embedding_model END
RETURNING interests, weekly_email, timezone
"""

# A new vote on the same paper replaces every column of the old one.
SAVE_VOTE = """
INSERT INTO feedback (user_id, item_id, vote) VALUES (%s, %s, %s)
ON CONFLICT (user_id, item_id) DO UPDATE
SET vote = excluded.vote, score = excluded.score, comment = excluded.comment,
    voted_at = excluded.voted_at
"""


class EmailTaken(Exception):
    """Another account has this email already (users.email is unique): a 409 (main.py)."""


def create_tables() -> None:
    """Create the tables that don't exist yet; existing tables and rows are left as they are."""
    with search.connect() as conn:
        conn.execute(SCHEMA)


def _add_user(conn, user: User) -> None:
    """Give the user their row if they have none. Lowercased: the UNIQUE rule is case-sensitive.

    Another uid with the same email happens when an account is deleted in Firebase and made
    again: the old row keeps the email, so the new account is refused rather than merged.
    """
    try:
        conn.execute(ADD_USER, (user.id, user.email.lower()))
    except psycopg.errors.UniqueViolation:
        raise EmailTaken(user.email) from None


def save_profile(user: User, profile: Profile) -> Profile:
    """Save the user's profile, replacing the one they had; returns it as stored."""
    with search.connect() as conn, conn.transaction():  # a failed save leaves no new user row
        _add_user(conn, user)
        row = conn.execute(SAVE_PROFILE, {"user_id": user.id, **profile.model_dump()}).fetchone()
    return Profile(**row)


def get_profile(user_id: str) -> Profile | None:
    """The user's profile, or None if they haven't saved one."""
    with search.connect() as conn:
        row = conn.execute(
            "SELECT interests, weekly_email, timezone FROM profiles WHERE user_id = %s", (user_id,)
        ).fetchone()
    return Profile(**row) if row else None


def save_vote(user: User, vote: Feedback) -> None:
    """Save a 👍/👎, replacing the user's earlier vote on that paper."""
    with search.connect() as conn, conn.transaction():  # a failed save leaves no new user row
        _add_user(conn, user)
        conn.execute(SAVE_VOTE, (user.id, vote.item_id, vote.vote))


def get_votes(user_id: str, item_ids: list[str]) -> dict[str, str]:
    """The user's 👍/👎 on these papers, by paper id ("up" or "down"); unvoted papers are left out."""
    with search.connect() as conn:
        rows = conn.execute(
            "SELECT item_id, vote FROM feedback WHERE user_id = %s AND item_id = ANY(%s)",
            (user_id, item_ids),
        ).fetchall()
    return {row["item_id"]: row["vote"] for row in rows}


def delete_user(conn, user_id: str) -> None:
    """Delete the user's row; their profile and votes go with it (ON DELETE CASCADE). DELETE /me
    (me.py) runs it last, after the tables that point to users."""
    conn.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
