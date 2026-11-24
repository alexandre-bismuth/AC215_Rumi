"""The accounts tables: users, their profiles and their 👍/👎, in the index's Postgres.

The API creates them when it starts (main.py), because `make app` doesn't run index, which
creates items and chunks. IF NOT EXISTS: a restart keeps the tables and their rows.
The columns are described in README.md (Accounts tables).
"""

import search

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per account. The email comes verified from the sign-in provider.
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


def create_tables() -> None:
    """Create the tables that don't exist yet; existing tables and rows are left as they are."""
    with search.connect() as conn:
        conn.execute(SCHEMA)
