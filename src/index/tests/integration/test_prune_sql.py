"""--prune on a real Postgres with pgvector: which editions keep their chunks, and what stays.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set (the command is at the top of test_run_day_sql.py). Everything is
created in its own schema, dropped at the end.
"""

import os
from datetime import date, timedelta

import main
import psycopg
import pytest

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
OPTIONS = "-c search_path=prune_test,public"
FIRST = date(2026, 11, 2)  # a Monday: papers every weekday


@pytest.fixture
def db(monkeypatch, data_dir):
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS prune_test CASCADE; CREATE SCHEMA prune_test")
    monkeypatch.setattr(
        main, "connect", lambda: psycopg.connect(TEST_DATABASE_URL, options=OPTIONS)
    )
    with main.connect() as conn:
        main.prepare(conn)
        main.name_column_model(conn, "embedding", main.LABEL)
    with psycopg.connect(TEST_DATABASE_URL, options=OPTIONS, autocommit=True) as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA prune_test CASCADE")


def add(db, day: date, kind: str = "paper", vector: bool = True) -> str:
    """One item of that day with two chunks, and its item vector unless vector=False."""
    item_id = f"{'arxiv' if kind == 'paper' else 'labnews'}:{day:%m%d}"
    db.execute("INSERT INTO items VALUES (%s, %s, 'arxiv', %s, 'T', 'A', 'u', now(), '{}', '{}',"
               " 'r')", (item_id, day, kind))  # fmt: skip
    for n in range(2):
        unit = [0.0] * main.DIMENSIONS
        unit[n] = 1.0
        db.execute("INSERT INTO chunks (chunk_id, item_id, ord, section_path, text, embedding,"
                   " run_id) VALUES (%s, %s, %s, '{}', 't', %s, 'r')",
                   (f"{item_id}#c{n:04d}", item_id, n, str(unit)))  # fmt: skip
    if vector:
        main.save_item_vectors(db, main.LABEL, [item_id])
    return item_id


def chunk_days(db) -> list[date]:
    query = "SELECT DISTINCT day FROM chunks JOIN items USING (item_id) ORDER BY day"
    return [d for (d,) in db.execute(query)]


def test_only_the_newest_four_editions_with_papers_keep_their_chunks(db):
    papers = [add(db, FIRST + timedelta(days=n)) for n in range(5)]  # Monday to Friday
    saturday = FIRST + timedelta(days=5)
    add(db, saturday, "announcement")  # no papers: not counted, and newer than the cut
    assert main.prune(saturday) == 2
    assert chunk_days(db) == [FIRST + timedelta(days=n) for n in range(1, 6)]
    # Monday's paper keeps its row and its vector: it can still be shown, found and related.
    assert db.execute("SELECT count(*) FROM items").fetchone()[0] == 6
    vectors = db.execute("SELECT item_id FROM item_vectors ORDER BY 1").fetchall()
    assert papers[0] in [v for (v,) in vectors]
    assert main.prune(saturday) == 0  # again: nothing more


def test_fewer_than_four_editions_with_papers_delete_nothing(db):
    for n in range(3):
        add(db, FIRST + timedelta(days=n))
    add(db, FIRST - timedelta(days=30), "announcement")  # old, but there aren't 4 paper days yet
    assert main.prune(FIRST + timedelta(days=2)) == 0
    assert len(chunk_days(db)) == 4


def test_an_earlier_day_never_touches_newer_editions(db):
    for n in range(6):
        add(db, FIRST + timedelta(days=n))
    # Run for Wednesday: only 3 editions with papers up to it, so nothing goes, Thursday's neither.
    assert main.prune(FIRST + timedelta(days=2)) == 0
    assert main.prune(FIRST + timedelta(days=4)) == 1 * 2  # Friday's run: Monday's chunks go
    assert chunk_days(db)[0] == FIRST + timedelta(days=1)


def test_an_item_without_its_vector_gets_it_before_its_chunks_go(db):
    old = add(db, FIRST, vector=False)
    for n in range(1, 5):
        add(db, FIRST + timedelta(days=n))
    main.prune(FIRST + timedelta(days=4))
    assert db.execute("SELECT model FROM item_vectors WHERE item_id = %s", (old,)).fetchone() == (
        main.LABEL,
    )
