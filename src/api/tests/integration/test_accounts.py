"""Tests for the accounts tables (accounts.py), created when the API starts, and the functions
that read and write them.

The tests on a real Postgres are skipped unless TEST_DATABASE_URL is set, as in
test_search_sql.py (its docstring shows how to start one). They create the tables in their own
schema, dropped at the end.
"""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import accounts
import main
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
        assert client.get("/health").json()["status"] == "database unavailable"
        assert client.get("/me").status_code == 200  # routes without a database still work
    assert "tables not created: connection refused" in caplog.text


def test_without_a_password_file_the_api_starts_and_profiles_answer_503(monkeypatch):
    monkeypatch.setattr(search, "PASSWORD_FILE", "/nonexistent/postgres_password")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 503
        response = client.get("/profile")
    assert response.status_code == 503
    assert "no database password" in response.json()["detail"]


def test_tables_a_failed_start_left_out_are_made_by_the_next_request(db, monkeypatch):
    # As if the database had been down when the API started.
    db.execute("DROP SCHEMA accounts_test CASCADE; CREATE SCHEMA accounts_test")
    monkeypatch.setattr(main, "tables_ready", False)
    client = TestClient(app)  # no "with": the startup doesn't run again
    first = client.get("/profile")
    assert first.status_code == 503
    assert first.json()["detail"] == "Service unavailable: try again in a minute"
    assert client.get("/profile").status_code == 404  # the tables exist: no profile yet
    assert main.tables_ready


def test_one_api_copy_at_a_time_makes_the_tables(db, monkeypatch):
    monkeypatch.setattr(main, "tables_ready", False)
    with connect() as other, other.transaction():  # another copy, making the tables
        other.execute("SELECT pg_advisory_xact_lock(%s)", (main.TABLES_LOCK,))
        waiting = threading.Thread(target=main.create_tables)
        waiting.start()
        waiting.join(timeout=0.5)
        assert waiting.is_alive() and not main.tables_ready  # it waits for the other copy
    waiting.join(timeout=5)
    assert main.tables_ready


def test_the_tables_are_created_and_creating_them_again_keeps_the_rows(db):
    tables = db.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = 'accounts_test'"
    ).fetchall()
    # Other modules create their tables at startup too.
    assert {"feedback", "profiles", "users"} <= {t["table_name"] for t in tables}
    add_user(db)
    accounts.create_tables()  # raises if the SQL fails, unlike the API's startup
    assert count(db, "users") == 1


def test_two_accounts_may_share_an_email_even_in_a_database_made_before(db):
    db.execute("ALTER TABLE users ADD CONSTRAINT users_email_key UNIQUE (email)")  # until 11/26
    accounts.create_tables()  # as the API's next start
    add_user(db)
    add_user(db, user_id="uid-2")  # e.g. deleted in Firebase and made again
    assert count(db, "users") == 2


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


def test_an_account_with_another_accounts_email_has_its_own_rows(db):
    # The uid is who the user is: an email someone else signed in with locks no one out.
    accounts.save_profile(ADA, RETRIEVAL)
    again = User(id="uid-2", email="ada@example.com")
    accounts.save_profile(again, RETRIEVAL.model_copy(update={"interests": "graphs"}))
    accounts.save_vote(again, Feedback(item_id=PAPER, vote="up"))
    assert accounts.get_profile(ADA.id) == RETRIEVAL
    assert (count(db, "users"), count(db, "profiles"), count(db, "feedback")) == (2, 2, 1)


def test_a_new_vote_keeps_the_score_and_comment(db):
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    db.execute("UPDATE feedback SET score = 0.7, comment = 'useful'")
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="down"))
    row = db.execute("SELECT vote, score, comment FROM feedback").fetchone()
    assert row == {"vote": "down", "score": pytest.approx(0.7), "comment": "useful"}


def test_a_profile_vector_is_kept_for_its_text_and_model(db, monkeypatch):
    accounts.save_profile(ADA, RETRIEVAL)
    vector = [0.5] * 1024
    accounts.store_vector(ADA.id, "retrieval", vector)
    assert accounts.stored_vector(ADA.id, "retrieval") == vector
    assert accounts.stored_vector(ADA.id, "graphs") is None  # another text
    # Saved again with new interests: the vector goes, and one made from the old text (a search
    # that started before the save) isn't kept.
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"interests": "graphs"}))
    accounts.store_vector(ADA.id, "retrieval", vector)
    assert db.execute("SELECT embedding FROM profiles").fetchone()["embedding"] is None
    accounts.store_vector(ADA.id, "graphs", vector)
    assert accounts.stored_vector(ADA.id, "graphs") == vector
    monkeypatch.setattr(search, "EMBED_MODEL", "Qwen/Qwen3-Embedding-0.6B@retrained")
    assert accounts.stored_vector(ADA.id, "graphs") is None  # made by another model


def test_a_new_users_two_first_writes_at_once_both_succeed(db):
    # e.g. two tabs: the second write waits for the first's users row, then uses it. With
    # user_id the only unique index, ON CONFLICT covers every interleaving; while users.email was
    # unique too, a rare one raised a UniqueViolation (409) instead.
    with ThreadPoolExecutor(1) as thread:
        with connect() as first, first.transaction():
            first.execute(accounts.ADD_USER, (ADA.id, ADA.email.lower()))  # not committed yet
            second = thread.submit(accounts.save_vote, ADA, Feedback(item_id=PAPER, vote="up"))
            time.sleep(0.2)  # the second is now waiting on the first
        second.result()
    assert (count(db, "users"), count(db, "feedback")) == (1, 1)


def test_a_vote_taken_back_is_deleted(db):
    accounts.save_vote(ADA, Feedback(item_id=PAPER, vote="up"))
    accounts.delete_vote(ADA.id, PAPER)
    accounts.delete_vote(ADA.id, PAPER)  # none left: nothing happens
    assert count(db, "feedback") == 0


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
    assert len(client.get("/digest").json()["relevant"]) == 6  # matched to the saved profile
    client.post("/feedback", json={"item_id": PAPER, "vote": "up"})
    users = db.execute("SELECT user_id, email FROM users").fetchall()
    assert users == [{"user_id": "dev-user", "email": "dev@rumi.local"}]
    assert count(db, "feedback") == 1


def add_chunks(db):
    """A tiny chunks table (index makes the real one): paper A has an Abstract chunk after its
    title block, paper B has none, so their vote passages (marked by index) are A's Abstract and
    B's first chunk. Two dimensions are enough for the means."""
    db.execute("""CREATE TABLE chunks (chunk_id text PRIMARY KEY, item_id text, ord int,
                                       section_path text[], embedding halfvec(2),
                                       vote_passage boolean)""")
    db.execute("""INSERT INTO chunks VALUES
                  ('a#c0', 'arxiv:a', 0, '{}', '[1,0]', false),
                  ('a#c1', 'arxiv:a', 1, '{Abstract}', '[0,1]', true),
                  ('b#c0', 'arxiv:b', 0, '{1 Introduction}', '[1,0]', true),
                  ('b#c1', 'arxiv:b', 1, '{2 Method}', '[0,1]', false)""")


def vote(user, item_id, up_or_down, minutes_ago=0):
    accounts.save_vote(user, Feedback(item_id=item_id, vote=up_or_down))
    with search.connect() as conn:
        conn.execute(
            "UPDATE feedback SET voted_at = now() - make_interval(mins => %s)"
            " WHERE user_id = %s AND item_id = %s",
            (minutes_ago, user.id, item_id),
        )


def test_votes_move_the_vector_with_each_papers_abstract_or_first_chunk(db):
    add_chunks(db)
    accounts.save_profile(ADA, RETRIEVAL)
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) is None  # no votes: the profile alone
    vote(ADA, "arxiv:a", "up")  # its Abstract chunk, [0, 1]
    vote(ADA, "arxiv:b", "down")  # no Abstract chunk: its first, [1, 0]
    vote(ADA, "arxiv:gone", "up")  # never had chunks: left out
    moved = accounts.with_votes(ADA.id, [1.0, 0.0])
    assert moved == pytest.approx(accounts.moved([1.0, 0.0], [0.0, 1.0], [1.0, 0.0]))
    # Once index deletes their other chunks (older than 4 editions), the votes count the same.
    db.execute("DELETE FROM chunks WHERE NOT vote_passage")
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) == pytest.approx(moved)


def test_only_votes_since_the_interests_changed_count(db):
    add_chunks(db)
    accounts.save_profile(ADA, RETRIEVAL)
    vote(ADA, "arxiv:a", "up", minutes_ago=0)
    # Another time zone or email choice keeps the votes: only new interests make them stale.
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"weekly_email": True}))
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) is not None
    vote(ADA, "arxiv:a", "up", minutes_ago=5)  # cast before the new interests below
    accounts.save_profile(ADA, RETRIEVAL.model_copy(update={"interests": "graphs"}))
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) is None
    vote(ADA, "arxiv:b", "up")  # after them: counts
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) == pytest.approx([1.0, 0.0])  # [1,0] + 4·[1,0]


def test_a_profile_from_before_interests_at_counts_votes_since_its_last_save(db):
    add_chunks(db)
    accounts.save_profile(ADA, RETRIEVAL)
    db.execute("UPDATE profiles SET interests_at = NULL, updated_at = now() - interval '1 hour'")
    vote(ADA, "arxiv:a", "up", minutes_ago=90)  # before the last save
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) is None
    vote(ADA, "arxiv:b", "up", minutes_ago=30)  # after it
    assert accounts.with_votes(ADA.id, [1.0, 0.0]) == pytest.approx([1.0, 0.0])
