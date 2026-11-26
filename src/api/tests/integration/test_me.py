"""Tests for the account routes (me.py): preferences, and deleting a user's data.

The checks on what is sent run anywhere. The SQL runs on a real Postgres, skipped unless
TEST_DATABASE_URL is set (test_search_sql.py's docstring shows how to start one), in its own
schema, dropped at the end.
"""

import os
import re
from pathlib import Path

import accounts
import me
import psycopg
import pytest
import search
import search_client
from fastapi.testclient import TestClient
from main import app
from models import User
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
client = TestClient(app)


@pytest.mark.parametrize("change", [
    {"timezone": "Mars/Olympus"},
    {"email_day": "funday"},
    {"email_time": "08:15"},
    {"email_time": "08:30:10"},
    {"weekly_email": "maybe"},
])  # fmt: skip
def test_a_wrong_preference_is_refused(change):
    assert client.patch("/me/preferences", json=change).status_code == 422


def test_the_account_routes_need_a_sign_in(monkeypatch):
    monkeypatch.delenv("SIGN_IN")
    assert client.get("/me/preferences").status_code == 401
    assert client.patch("/me/preferences", json={"weekly_email": True}).status_code == 401
    assert client.delete("/me").status_code == 401


def test_every_delete_user_is_run_by_delete_me():
    """A module that keeps rows about users has a delete_user (ui-lanes.md); forgetting to list it
    in me.DELETERS would leave its rows after a user deletes their data."""
    api = Path(__file__).parents[2]
    defining = {path.stem for path in api.glob("*.py")
                if re.search(r"^def delete_user\(", path.read_text(), re.MULTILINE)}  # fmt: skip
    assert defining == {f.__module__ for f in me.DELETERS}
    assert me.DELETERS[-1] is accounts.delete_user  # the users row last: others point to it


# ---- On a real Postgres ----

ADA = User(id="uid-1", email="ada@example.com")


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    options = "-c search_path=me_test,public"
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options=options)  # fmt: skip


@pytest.fixture
def db(monkeypatch):
    """An empty test schema with the accounts tables, as the API's startup makes them."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS me_test CASCADE")
        conn.execute("CREATE SCHEMA me_test")
    monkeypatch.setattr(search, "connect", connect)
    with TestClient(app):  # "with" runs the API's startup
        pass
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA me_test CASCADE")


def test_a_new_user_has_the_defaults(db):
    assert client.get("/me/preferences").json() == {
        "weekly_email": False, "email_day": "monday", "email_time": "08:30", "timezone": "UTC",
    }  # fmt: skip
    assert db.execute("SELECT count(*) FROM users").fetchone()["count"] == 0  # reading made no row


def test_a_change_saves_only_what_is_sent(db):
    first = client.patch("/me/preferences", json={"weekly_email": True, "timezone": "Asia/Tokyo"})
    assert first.status_code == 200
    second = client.patch("/me/preferences", json={"email_day": "friday", "email_time": "18:00"})
    expected = {"weekly_email": True, "email_day": "friday", "email_time": "18:00",
                "timezone": "Asia/Tokyo"}  # fmt: skip
    assert second.json() == expected
    assert client.get("/me/preferences").json() == expected


def test_a_change_with_another_accounts_email_is_refused(db):
    db.execute("INSERT INTO users (user_id, email) VALUES ('uid-old', 'dev@rumi.local')")
    response = client.patch("/me/preferences", json={"weekly_email": True})
    assert response.status_code == 409


def test_the_columns_keep_the_choices_profiles_had_and_are_added_once(db):
    """A database from before: users without the columns, profiles with the choices."""
    db.execute("""
        ALTER TABLE users DROP COLUMN weekly_email, DROP COLUMN email_day, DROP COLUMN email_time,
                          DROP COLUMN timezone;
        INSERT INTO users (user_id, email) VALUES ('uid-1', 'ada@example.com');
        INSERT INTO profiles (user_id, interests, weekly_email, timezone)
        VALUES ('uid-1', 'retrieval', true, 'Europe/Paris');
    """)
    me.create_columns()
    row = db.execute("SELECT weekly_email, timezone FROM users").fetchone()
    assert row == {"weekly_email": True, "timezone": "Europe/Paris"}

    db.execute("UPDATE users SET timezone = 'Asia/Tokyo'")  # changed on /account since
    me.create_columns()  # the next start
    assert db.execute("SELECT timezone FROM users").fetchone()["timezone"] == "Asia/Tokyo"


def test_delete_me_deletes_the_user_their_profile_and_votes(db):
    client.post("/profile", json={"interests": "retrieval"})
    client.post("/feedback", json={"item_id": "arxiv:2501.12948", "vote": "up"})
    db.execute("INSERT INTO users (user_id, email) VALUES ('uid-2', 'grace@example.com')")
    search_client._reasons["dev-user"] = {"arxiv:1": ("short", "long")}

    assert client.delete("/me").status_code == 204
    for table in ("users", "profiles", "feedback"):
        assert db.execute(f"SELECT user_id FROM {table}").fetchall() in ([{"user_id": "uid-2"}], [])
    assert "dev-user" not in search_client._reasons
    assert client.delete("/me").status_code == 204  # nothing left: still done


def test_if_one_part_fails_delete_me_deletes_nothing(db, monkeypatch):
    client.post("/profile", json={"interests": "retrieval"})

    def broken(conn, user_id):
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(me, "DELETERS", [accounts.delete_user, broken])
    assert client.delete("/me").status_code == 503
    assert db.execute("SELECT count(*) FROM profiles").fetchone()["count"] == 1
