"""retention on a test database. Skipped unless TEST_DATABASE_URL is set (CI sets it) to
a throwaway Postgres with pgvector, as src/load_posts/tests/test_main.py shows how to start.
Everything is created in its own schema, dropped at the end.
"""

import json
import os
from datetime import date, timedelta

import psycopg
import pytest
import retention

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
DAY = date(2026, 12, 24)
# The columns retention reads, as index makes them (src/index/main.py).
SCHEMA = """
CREATE TABLE items (item_id text PRIMARY KEY, day date NOT NULL);
CREATE TABLE chunks (chunk_id text PRIMARY KEY,
                     item_id text NOT NULL REFERENCES items ON DELETE CASCADE);
"""


@pytest.fixture(autouse=True)
def on_day(monkeypatch):
    """Today, as retention sees it: the day the tests run it for."""
    monkeypatch.setattr(retention, "today", lambda: DAY)


@pytest.fixture
def db(monkeypatch, tmp_path):
    """An empty schema of its own, which retention.connect() also uses."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    options = "-c search_path=retention_test"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS retention_test CASCADE; CREATE SCHEMA retention_test")
    monkeypatch.setattr(
        retention, "connect", lambda: psycopg.connect(TEST_DATABASE_URL, options=options)
    )
    with psycopg.connect(TEST_DATABASE_URL, options=options, autocommit=True) as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA retention_test CASCADE")


@needs_db
def test_passages_of_editions_older_than_21_days_are_deleted_and_nothing_else(db, tmp_path):
    db.execute(SCHEMA)
    for back in [0, 20, 21, 30]:  # 12/24, 12/04 (kept, the 21st edition), 12/03, 11/24
        item = f"arxiv:{back}"
        db.execute("INSERT INTO items VALUES (%s, %s)", (item, DAY - timedelta(days=back)))
        db.execute("INSERT INTO chunks VALUES (%s, %s), (%s, %s)",
                   (f"{item}#c0", item, f"{item}#c1", item))  # fmt: skip

    assert retention.run_day(DAY) == 4

    left = db.execute("SELECT DISTINCT item_id FROM chunks ORDER BY 1").fetchall()
    assert left == [("arxiv:0",), ("arxiv:20",)]
    assert db.execute("SELECT count(*) FROM items").fetchone() == (4,)  # items all stay
    (manifest,) = tmp_path.glob("manifests/retention/*.json")
    assert json.loads(manifest.read_text())["params"]["oldest_kept"] == "2026-12-04"


@needs_db
def test_the_newest_day_keeps_its_passages_however_old(db):
    """The first run on a database whose latest day is old: the front page still searches it."""
    db.execute(SCHEMA)
    for item, day in [("arxiv:old", date(2026, 10, 9)), ("arxiv:latest", date(2026, 11, 16))]:
        db.execute("INSERT INTO items VALUES (%s, %s)", (item, day))
        db.execute("INSERT INTO chunks VALUES (%s, %s)", (f"{item}#c0", item))

    assert retention.run_day(DAY) == 1
    assert db.execute("SELECT item_id FROM chunks").fetchall() == [("arxiv:latest",)]


@needs_db
def test_a_database_without_chunks_is_left_alone(db):
    assert retention.run_day(DAY) == 0


def test_connect_reads_the_password_file(monkeypatch, tmp_path):
    (tmp_path / "password").write_text("secret\n")
    monkeypatch.setattr(retention, "PASSWORD_FILE", str(tmp_path / "password"))
    seen = {}
    monkeypatch.setattr(retention.psycopg, "connect", lambda url, password: seen.update(p=password))
    retention.connect()
    assert seen["p"] == "secret"


def test_a_day_after_today_is_refused_before_touching_the_database(monkeypatch):
    """A mistyped year in the Run button (2027-12-24) would delete every passage but one day's."""
    monkeypatch.setattr(retention, "connect", lambda: pytest.fail("connected"))
    with pytest.raises(SystemExit, match="after today"):
        retention.run_day(DAY + timedelta(days=365))
