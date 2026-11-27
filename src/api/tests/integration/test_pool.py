"""Tests for search.connect()'s connection pool on a real Postgres.

Skipped unless TEST_DATABASE_URL is set (test_search_sql.py's docstring shows how to start one).
"""

import os

import main
import psycopg
import pytest
import search
from fastapi.testclient import TestClient
from main import app

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
def password(monkeypatch, tmp_path):
    """search.connect() pointed at the test database, with no pool made yet; closed at the end.
    Returns the password file."""
    file = tmp_path / "postgres_password"
    file.write_text(psycopg.conninfo.conninfo_to_dict(TEST_DATABASE_URL)["password"])
    monkeypatch.setattr(search, "DATABASE_URL", TEST_DATABASE_URL)
    monkeypatch.setattr(search, "PASSWORD_FILE", str(file))
    monkeypatch.setattr(search, "_pool", None)
    yield file
    if search._pool:
        search._pool.close()


def backend(conn) -> int:
    """The Postgres process serving this connection: one per connection."""
    return conn.execute("SELECT pg_backend_pid() AS pid").fetchone()["pid"]


def test_requests_reuse_a_few_connections_each_with_a_time_limit(password):
    with search.connect() as conn:
        assert conn.execute("SHOW statement_timeout").fetchone()["statement_timeout"] == "10s"
    password.unlink()  # read once, when the pool was made
    backends = set()
    for _ in range(10):
        with search.connect() as conn:
            backends.add(backend(conn))
    assert len(backends) <= search.POOL_SIZE < 10


def test_a_connection_the_database_dropped_is_replaced(password):
    with search.connect() as conn:
        dropped = backend(conn)
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
        admin.execute("SELECT pg_terminate_backend(%s)", (dropped,))  # e.g. Cloud SQL restarted
    with search.connect() as conn:  # checked before it is handed out
        assert backend(conn) != dropped


def test_options_in_the_database_url_are_kept(password, monkeypatch):
    # compare_retrieval.py points every connection at its scratch schema this way.
    url = f"{TEST_DATABASE_URL}?options=-c%20search_path%3Dscratch%2Cpublic"
    monkeypatch.setattr(search, "DATABASE_URL", url)
    with search.connect() as conn:
        assert conn.execute("SHOW search_path").fetchone()["search_path"] == "scratch,public"


def test_health_says_ok_when_the_database_answers(password):
    response = TestClient(app).get("/health")
    assert response.status_code == 200 and response.json()["status"] == "ok"


def test_the_startup_makes_the_tables_through_the_pool(password, monkeypatch):
    # The lock holds one connection while each module takes another.
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
        admin.execute("DROP SCHEMA IF EXISTS pool_test CASCADE; CREATE SCHEMA pool_test")
    url = f"{TEST_DATABASE_URL}?options=-c%20search_path%3Dpool_test%2Cpublic"
    monkeypatch.setattr(search, "DATABASE_URL", url)
    monkeypatch.setattr(main, "tables_ready", False)
    try:
        with TestClient(app):
            assert main.tables_ready
    finally:
        with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as admin:
            admin.execute("DROP SCHEMA pool_test CASCADE")
