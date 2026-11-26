"""Tests for the accounts tables (accounts.py), created when the API starts, and the functions
that read and write them.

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
from models import Feedback, Profile, User
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
ADA = User(id="uid-1", email="Ada@Example.com")
RETRIEVAL = Profile(interests="retrieval", weekly_email=False, timezone="Europe/Paris")
PAPER = "arxiv:2610.13672"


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


def test_without_a_password_file_the_api_starts_and_profiles_answer_503(monkeypatch):
    monkeypatch.setattr(search, "PASSWORD_FILE", "/nonexistent/postgres_password")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        response = client.get("/profile")
    assert response.status_code == 503
    assert "no database password" in response.json()["detail"]


def test_the_tables_are_created_and_creating_them_again_keeps_the_rows(db):
    tables = db.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'accounts_test'"
    ).fetchall()
    # Other modules create their tables at startup too.
    assert {"feedback", "profiles", "users"} <= {t["table_name"] for t in tables}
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
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute(
            "INSERT INTO feedback (user_id, item_id, vote) VALUES ('uid-1', %s, 'maybe')", (PAPER,)
        )
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    first = db.execute("SELECT voted_at FROM feedback").fetchone()["voted_at"]
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="down"))
    [row] = db.execute("SELECT vote, voted_at FROM feedback").fetchall()
    assert row["vote"] == "down" and row["voted_at"] > first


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


def test_a_profile_is_saved_and_read_back(db):
    assert accounts.get_profile(ADA.id) is None
    assert accounts.save_profile(ADA, RETRIEVAL) == RETRIEVAL
    assert accounts.get_profile(ADA.id) == RETRIEVAL


def test_saving_again_updates_the_profile_and_its_time(db):
    accounts.save_profile(ADA, RETRIEVAL)
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"weekly_email": True}))
    assert accounts.get_profile(ADA.id).weekly_email is True
    row = db.execute("SELECT created_at, updated_at FROM profiles").fetchone()
    assert row["updated_at"] > row["created_at"]


def test_new_interests_clear_the_stored_vector_and_other_changes_keep_it(db):
    def stored_vector():
        sql = "SELECT embedding IS NOT NULL AS saved, embedding_model FROM profiles"
        row = db.execute(sql).fetchone()
        return row["saved"], row["embedding_model"]

    accounts.save_profile(ADA, RETRIEVAL)
    vector = str([0.1] * 1024)
    db.execute("UPDATE profiles SET embedding = %s, embedding_model = 'rev-1'", (vector,))
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"weekly_email": True}))
    assert stored_vector() == (True, "rev-1")
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"interests": "speech"}))
    assert stored_vector() == (False, None)


def test_the_first_write_creates_the_user_once_with_a_lowercased_email(db):
    accounts.save_profile(ADA, RETRIEVAL)
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    accounts.save_profile(ADA, RETRIEVAL)
    users = db.execute("SELECT user_id, email FROM users").fetchall()
    assert users == [{"user_id": "uid-1", "email": "ada@example.com"}]


def test_votes_are_read_back_for_the_papers_asked_only(db):
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    accounts.save_vote(ADA, Feedback(item_id="arxiv:2610.00001", vote="down"))
    accounts.save_vote(
        User(id="uid-2", email="grace@example.com"), Feedback(item_id=PAPER, vote="down")
    )
    assert accounts.get_votes(ADA.id, [PAPER, "arxiv:2610.99999"]) == {PAPER: "up"}
    assert accounts.get_votes(ADA.id, []) == {}


def test_a_new_email_from_the_provider_replaces_the_old(db):
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    moved = ADA.model_copy(update={"email": "ada@new.example"})
    accounts.save_vote(moved, Feedback(item_id=PAPER, vote="down"))
    assert db.execute("SELECT email FROM users").fetchall() == [{"email": "ada@new.example"}]


def test_another_account_with_the_same_email_is_refused_and_writes_nothing(db):
    accounts.save_profile(ADA, RETRIEVAL)
    again = User(id="uid-2", email="ada@example.com")  # e.g. deleted in Firebase and made again
    with pytest.raises(accounts.EmailTaken):
        accounts.save_profile(again, RETRIEVAL)
    with pytest.raises(accounts.EmailTaken):
        accounts.save_vote(again, Feedback(item_id=PAPER, vote="up"))
    assert (count(db, "users"), count(db, "profiles"), count(db, "feedback")) == (1, 1, 0)


def test_a_vote_before_any_profile(db):
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    assert (count(db, "users"), count(db, "profiles"), count(db, "feedback")) == (1, 0, 1)


def test_a_failed_save_leaves_no_user_row(db):
    empty = Profile.model_construct(interests="", weekly_email=True, timezone="UTC")  # unchecked
    with pytest.raises(psycopg.errors.CheckViolation):
        accounts.save_profile(ADA, empty)
    assert count(db, "users") == 0


def test_the_routes_keep_the_profile_and_votes_in_the_database(db):
    client = TestClient(app)
    profile = {"interests": "retrieval", "weekly_email": False, "timezone": "Europe/Paris"}
    assert client.post("/profile", json=profile).json() == profile
    assert client.get("/profile").json() == profile
    assert len(client.get("/digest").json()["relevant"]) == 5  # matched to the saved profile
    client.post("/feedback", json={"item_id": PAPER, "vote": "up"})
    users = db.execute("SELECT user_id, email FROM users").fetchall()
    assert users == [{"user_id": "dev-user", "email": "dev@rumi.local"}]
    assert count(db, "feedback") == 1
