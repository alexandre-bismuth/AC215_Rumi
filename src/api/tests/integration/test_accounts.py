"""Tests for the accounts tables (accounts.py), created when the API starts.

The tests on a real Postgres are skipped unless TEST_DATABASE_URL is set, as in
test_search_sql.py (its docstring shows how to start one). They create the tables in their own
schema, dropped at the end.
"""

import os

import accounts
import psycopg
import pytest
import search
from fastapi.testclient import TestClient
from main import app
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    options = "-c search_path=accounts_test,public"
    return psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=options
    )


@pytest.fixture
def db(monkeypatch):
    """A connection to an empty test schema; the API's startup creates the tables in it."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        # In public, before the search path changes: the schema below is dropped at the end.
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS accounts_test CASCADE")
        conn.execute("CREATE SCHEMA accounts_test")
    monkeypatch.setattr(search, "connect", connect)
    with TestClient(app):  # "with" runs the API's startup
        pass
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA accounts_test CASCADE")


def add_user(db, user_id="uid-1", email="ada@example.com"):
    db.execute("INSERT INTO users (user_id, email) VALUES (%s, %s)", (user_id, email))


def count(db, table):
    return db.execute(f"SELECT count(*) FROM {table}").fetchone()["count"]


def test_the_api_starts_without_a_database(monkeypatch, caplog):
    def unreachable():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(search, "connect", unreachable)
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
    assert "accounts tables not created: connection refused" in caplog.text


def test_the_tables_are_created_and_creating_them_again_keeps_the_rows(db):
    tables = db.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'accounts_test'"
    ).fetchall()
    assert sorted(t["table_name"] for t in tables) == ["feedback", "profiles", "users"]
    add_user(db)
    accounts.create_tables()  # raises if the SQL fails, unlike the API's startup
    assert count(db, "users") == 1


def test_one_account_per_email(db):
    add_user(db)
    with pytest.raises(psycopg.errors.UniqueViolation):
        add_user(db, user_id="uid-2")


def test_a_profile_has_defaults_and_its_vector_names_its_model(db):
    add_user(db)
    db.execute("INSERT INTO profiles (user_id, interests) VALUES ('uid-1', 'retrieval')")
    profile = db.execute("SELECT * FROM profiles").fetchone()
    assert profile["weekly_email"] is True and profile["timezone"] == "UTC"
    assert profile["embedding"] is None

    vector = str([0.1] * 1024)
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE profiles SET embedding = %s", (vector,))
    db.execute("UPDATE profiles SET embedding = %s, embedding_model = 'rev-1'", (vector,))
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE profiles SET interests = %s", ("x" * 2001,))


def test_a_vote_is_up_or_down_and_a_new_vote_replaces_the_old(db):
    add_user(db)
    vote = """
        INSERT INTO feedback (user_id, item_id, vote) VALUES ('uid-1', 'arxiv:2610.13672', %s)
        ON CONFLICT (user_id, item_id) DO UPDATE
        SET vote = excluded.vote, score = excluded.score, comment = excluded.comment,
            voted_at = excluded.voted_at
    """
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(vote, ("maybe",))
    db.execute(vote, ("up",))
    db.execute(vote, ("down",))
    assert [row["vote"] for row in db.execute("SELECT vote FROM feedback")] == ["down"]


def test_deleting_a_user_deletes_their_profile_and_feedback(db):
    add_user(db)
    add_user(db, user_id="uid-2", email="grace@example.com")
    for user_id in ("uid-1", "uid-2"):
        db.execute("INSERT INTO profiles (user_id, interests) VALUES (%s, 'retrieval')", (user_id,))
        db.execute(
            "INSERT INTO feedback (user_id, item_id, vote) VALUES (%s, 'arxiv:2610.13672', 'up')",
            (user_id,),
        )
    db.execute("DELETE FROM users WHERE user_id = 'uid-1'")
    assert (count(db, "profiles"), count(db, "feedback")) == (1, 1)  # uid-2's are kept
