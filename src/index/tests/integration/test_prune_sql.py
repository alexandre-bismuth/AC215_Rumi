"""--prune on a real Postgres with pgvector: which editions keep their chunks, what stays, and that a
reader's votes on older papers count as before.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set (the command is at the top of test_run_day_sql.py). Everything is
created in its own schema, dropped at the end.
"""

import ast
import json
import os
from datetime import date, timedelta
from pathlib import Path

import main
import numpy as np
import psycopg
import pytest
from pgvector.psycopg import register_vector

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
OPTIONS = "-c search_path=prune_test,public"
FIRST = date(2026, 11, 2)  # a Monday


def api_query(name: str) -> str:
    """A query of the API's accounts.py, as written there: the test runs the real one."""
    source = Path(main.__file__).parents[1] / "api" / "accounts.py"
    for node in ast.parse(source.read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == name:
            return ast.literal_eval(node.value)
    raise LookupError(name)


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
        register_vector(conn)
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA prune_test CASCADE")


def unit(axis: int) -> list[float]:
    vector = [0.0] * main.DIMENSIONS
    vector[axis] = 1.0
    return vector


def add(db, day: date, kind: str = "paper", vector: bool = True) -> str:
    """One item of that day with three chunks along axes 0, 1, 2; a paper's second chunk is its
    Abstract (its vote passage), an announcement has none (its first is). Then its vote passage
    and item vector, as index's load does, unless vector=False."""
    item_id = f"{'arxiv' if kind == 'paper' else 'labnews'}:{day:%m%d}"
    db.execute("INSERT INTO items VALUES (%s, %s, 'arxiv', %s, 'T', 'A', 'u', now(), '{}', '{}',"
               " 'r')", (item_id, day, kind))  # fmt: skip
    for n in range(3):
        section = "Abstract" if kind == "paper" and n == 1 else "Intro"
        db.execute("INSERT INTO chunks (chunk_id, item_id, ord, section_path, text, embedding,"
                   " run_id) VALUES (%s, %s, %s, %s, 't', %s, 'r')",
                   (f"{item_id}#c{n:04d}", item_id, n, [section], str(unit(n))))  # fmt: skip
    db.execute(main.VOTE_PASSAGES, {"items": [item_id]})
    if vector:
        main.save_item_vectors(db, main.LABEL, [item_id])
    return item_id


def chunk_days(db) -> dict[date, int]:
    query = "SELECT day, count(*) FROM chunks JOIN items USING (item_id) GROUP BY 1 ORDER BY 1"
    return dict(db.execute(query).fetchall())


def item_vectors(db) -> dict:
    rows = db.execute("SELECT item_id, model, embedding FROM item_vectors")
    return {(i, m): v.to_numpy().tolist() for i, m, v in rows}


def test_older_editions_keep_only_each_items_vote_passage(db):
    for n in range(5):  # Monday to Friday
        add(db, FIRST + timedelta(days=n))
    saturday = FIRST + timedelta(days=5)
    add(db, saturday, "announcement")  # no papers: not counted, and newer than the cut
    vectors = item_vectors(db)
    assert main.prune() == 2
    assert chunk_days(db) == {FIRST: 1} | {FIRST + timedelta(days=n): 3 for n in range(1, 6)}
    query = "SELECT chunk_id FROM chunks JOIN items USING (item_id) WHERE day = %s"
    assert db.execute(query, (FIRST,)).fetchone()[0].endswith("#c0001")  # its Abstract chunk
    # Every item keeps its row and its vector, never computed again from that one chunk.
    assert db.execute("SELECT count(*) FROM items").fetchone()[0] == 6
    assert main.prune() == 0  # again: nothing more
    assert item_vectors(db) == vectors


def test_fewer_than_four_editions_with_papers_delete_nothing(db):
    for n in range(3):
        add(db, FIRST + timedelta(days=n))
    add(db, FIRST - timedelta(days=30), "announcement")  # old, but there aren't 4 paper days yet
    assert main.prune() == 0
    assert sum(chunk_days(db).values()) == 12


def test_items_dated_after_today_stop_the_prune(db):
    for n in range(5):
        add(db, FIRST + timedelta(days=n))
    add(db, date(2999, 1, 1))
    with pytest.raises(SystemExit, match="after today"):
        main.prune()
    assert sum(chunk_days(db).values()) == 18  # nothing deleted


def test_an_item_without_its_vector_gets_it_before_its_chunks_go(db):
    old = add(db, FIRST, vector=False)
    for n in range(1, 5):
        add(db, FIRST + timedelta(days=n))
    main.prune()
    query = "SELECT embedding FROM item_vectors WHERE item_id = %s"
    (vector,) = db.execute(query, (old,)).fetchone()
    assert np.allclose(vector.to_numpy()[:3], [1 / 3] * 3, atol=1e-3)  # the mean of all three


def vote_means(db) -> dict[str, list[float]]:
    """The API's VOTE_MEANS for the reader: the mean vector of their up votes and of their downs."""
    rows = db.execute(api_query("VOTE_MEANS"), ("reader",)).fetchall()
    return {vote: [round(x, 3) for x in json.loads(mean)] for vote, mean in rows}


def test_votes_on_older_papers_count_as_before_six_editions_later(db, monkeypatch):
    db.execute("CREATE TABLE profiles (user_id text, interests_at timestamptz, "
               "updated_at timestamptz)")  # fmt: skip
    db.execute("CREATE TABLE feedback (user_id text, item_id text, vote text, "
               "voted_at timestamptz)")  # fmt: skip
    db.execute("INSERT INTO profiles VALUES ('reader', now() - interval '1 day', now())")
    paper, announcement = add(db, FIRST), add(db, FIRST, "announcement")
    db.execute("INSERT INTO feedback VALUES ('reader', %s, 'up', now()), "
               "('reader', %s, 'down', now())", (paper, announcement))  # fmt: skip
    before = vote_means(db)
    assert before["up"][:3] == [0, 1, 0] and before["down"][:3] == [1, 0, 0]
    # Six mornings: one edition added, then the older ones pruned.
    for n in range(1, 7):
        add(db, FIRST + timedelta(days=n))
        main.prune()
    assert chunk_days(db)[FIRST] == 2  # the paper's Abstract chunk, the announcement's first
    assert vote_means(db) == before
    # A model change re-embeds the vote passages like any other chunk.
    base = main.LABEL
    monkeypatch.setattr(main, "LABEL", "rumi-embedder@new")

    class NewModel:
        def encode(self, texts, **options):
            return np.stack([np.array(unit(5), dtype=np.float32) for _ in texts])

    monkeypatch.setattr(main, "cpu_model", NewModel)
    monkeypatch.setattr(main, "EMBED_URL", "")
    main.reembed()
    main.switch()
    after = vote_means(db)
    assert after["up"][5] == 1 and after["down"][5] == 1
    # The pruned paper keeps only the old model's item vector; the window's 4 items get the new.
    vectors = item_vectors(db)
    assert [m for i, m in vectors if i == paper] == [base]
    assert sum(m == "rumi-embedder@new" for _, m in vectors) == 4
    assert main.prune() == 0  # the vote passages stay through the switch


def test_an_item_loaded_again_under_a_newer_day_meanwhile_keeps_its_chunks(db, monkeypatch):
    old = add(db, FIRST)
    for n in range(1, 5):
        add(db, FIRST + timedelta(days=n))
    save = main.save_item_vectors

    def reload_meanwhile(conn, model, items):  # between the list of old items and the delete
        db.execute("UPDATE items SET day = %s WHERE item_id = %s", (FIRST + timedelta(days=4), old))
        save(conn, model, items)

    monkeypatch.setattr(main, "save_item_vectors", reload_meanwhile)
    assert main.prune() == 0
    assert chunk_days(db) == {FIRST + timedelta(days=n): 3 for n in range(1, 4)} | {
        FIRST + timedelta(days=4): 6
    }  # its 3 chunks, now on Friday, all kept
