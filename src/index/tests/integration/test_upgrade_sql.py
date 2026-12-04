"""Upgrading a database made before item vectors, on a real Postgres with pgvector: the layout of
the example day and of the days loaded before (full-precision vectors with an HNSW index, the
embedded text stored whole).

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set (the command is at the top of test_run_day_sql.py). Everything is
created in its own schema, dropped at the end.
"""

import os
import threading
import time
from datetime import date

import main
import numpy as np
import psycopg
import pytest
from day import DAY, chunk, paper, write_arxiv
from pgvector.psycopg import register_vector

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
OPTIONS = "-c search_path=upgrade_test,public"
BASE = main.LABEL
OLD_DAY = date(2026, 10, 8)  # the old layout's days: before the one run_day loads

# The tables as index made them before item vectors (the columns that matter here).
OLD_LAYOUT = """
CREATE TABLE items (item_id text PRIMARY KEY, day date NOT NULL, source text NOT NULL,
    kind text NOT NULL, title text NOT NULL, abstract text NOT NULL, url text NOT NULL,
    published_at timestamptz NOT NULL, categories text[] NOT NULL, details jsonb NOT NULL,
    run_id text NOT NULL);
CREATE TABLE chunks (chunk_id text PRIMARY KEY,
    item_id text NOT NULL REFERENCES items ON DELETE CASCADE, ord int NOT NULL,
    section_path text[] NOT NULL, text text NOT NULL, text_for_embedding text NOT NULL,
    embedding vector(1024) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    run_id text NOT NULL);
CREATE INDEX chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
INSERT INTO items VALUES
    ('arxiv:1', '2026-10-08', 'arxiv', 'paper', 'One', 'An abstract', 'u', now(), '{}', '{}', 'r'),
    ('arxiv:2', '2026-10-08', 'arxiv', 'paper', 'Two', 'An abstract', 'u', now(), '{}', '{}', 'r');
"""


def unit(*axes: int) -> np.ndarray:
    vector = np.zeros(main.DIMENSIONS, dtype=np.float32)
    vector[list(axes)] = 1
    return vector / np.linalg.norm(vector)


# (chunk, item, text, text_for_embedding, vector): a passage embedded with its prefix, and one
# whose text alone was embedded (the example day's placeholder text).
CHUNKS = [
    ("arxiv:1#c0000", "arxiv:1", "first", "One > Intro\nfirst", unit(0)),
    ("arxiv:1#c0001", "arxiv:1", "second", "One > Intro > 1.1 A\nsecond", unit(2)),
    ("arxiv:2#c0000", "arxiv:2", "Not included.", "Not included.", unit(1)),
]


@pytest.fixture
def db(monkeypatch):
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS upgrade_test CASCADE; CREATE SCHEMA upgrade_test")
    monkeypatch.setattr(
        main, "connect", lambda: psycopg.connect(TEST_DATABASE_URL, options=OPTIONS)
    )
    with psycopg.connect(TEST_DATABASE_URL, options=OPTIONS, autocommit=True) as conn:
        register_vector(conn)
        conn.execute(OLD_LAYOUT)
        conn.cursor().executemany(
            "INSERT INTO chunks (chunk_id, item_id, ord, section_path, text, text_for_embedding,"
            " embedding, run_id) VALUES (%s, %s, right(%s, 1)::int, '{Intro}', %s, %s, %s, 'r')",
            [(c[0], c[1], c[0], *c[2:]) for c in CHUNKS],
        )
        main.name_column_model(conn, "embedding", BASE)
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA upgrade_test CASCADE")


def upgrade() -> None:
    main.upgrade_only()  # --upgrade


def layout(db) -> dict:
    """What a reader sees: column types, vector indexes, every chunk, the models' names."""
    return {
        "types": dict(db.execute(main.COLUMN_TYPES).fetchall()),
        "hnsw": db.execute(
            "SELECT count(*) FROM pg_indexes WHERE indexname = 'chunks_embedding'"
        ).fetchone()[0],
        "chunks": db.execute(
            "SELECT chunk_id, text, embedding::vector::text FROM chunks ORDER BY 1"
        ).fetchall(),
        "model": main.column_model(db, "embedding"),
        "not kept in the row": [c for (c,) in db.execute(main.NOT_PLAIN)],
    }


def test_upgrade_keeps_every_chunk_in_half_precision_without_the_index(db):
    before = layout(db)
    upgrade()
    after = layout(db)
    assert after["types"]["embedding"] == "halfvec" and "text_for_embedding" not in after["types"]
    assert after["hnsw"] == 0 and after["model"] == BASE  # the model's name stays with its column
    assert after["not kept in the row"] == []  # the vectors are in the row, not in TOAST
    # Every chunk kept, its vector the same to half precision (unit vectors along axes here).
    assert after["chunks"] == before["chunks"]
    # The embedded text can be rebuilt as the re-embed does: prefix, a line break, the text.
    rebuilt = db.execute("SELECT concat_ws(E'\\n', prefix, text) FROM chunks ORDER BY chunk_id")
    assert [t for (t,) in rebuilt] == [c[3] for c in CHUNKS]
    # Each item's vote passage marked: its first chunk here (no Abstract section).
    marked = db.execute("SELECT chunk_id FROM chunks WHERE vote_passage ORDER BY 1").fetchall()
    assert [c for (c,) in marked] == ["arxiv:1#c0000", "arxiv:2#c0000"]
    # Each item's vector: the mean of its chunks'.
    rows = db.execute("SELECT item_id, model, day, embedding FROM item_vectors ORDER BY 1")
    vectors = {(i, m, d): v.to_numpy() for i, m, d, v in rows}
    assert list(vectors) == [("arxiv:1", BASE, OLD_DAY), ("arxiv:2", BASE, OLD_DAY)]
    assert np.allclose(vectors["arxiv:1", BASE, OLD_DAY], (unit(0) + unit(2)) / 2, atol=1e-3)


def test_a_second_upgrade_only_reads(db):
    upgrade()
    query = "SELECT relfilenode FROM pg_class WHERE relname = 'chunks'"
    (file,) = db.execute(query).fetchone()
    upgrade()
    assert db.execute(query).fetchone()[0] == file  # not rewritten again


def test_an_older_re_embed_in_a_second_column_is_dropped(db):
    # Re-embeds now go to chunk_vectors_next: one in progress in the old layout is run again.
    db.execute("ALTER TABLE chunks ADD COLUMN embedding_next vector(1024)")
    db.execute("UPDATE chunks SET embedding_next = embedding")
    upgrade()
    assert "embedding_next" not in layout(db)["types"]
    assert layout(db)["types"]["embedding"] == "halfvec"


def test_an_embedded_text_that_cannot_be_rebuilt_stops_the_upgrade_and_changes_nothing(db):
    db.execute(
        "UPDATE chunks SET text_for_embedding = 'rewritten' WHERE chunk_id = 'arxiv:1#c0000'"
    )
    before = layout(db)
    with pytest.raises(RuntimeError, match="nothing upgraded: 1 passages' text_for_embedding"):
        upgrade()
    assert layout(db) == before


def test_a_database_without_the_models_name_holds_the_base_models_vectors(db, monkeypatch):
    monkeypatch.setattr(main, "LABEL", "rumi-embedder@20261204-test")  # index set to another
    db.execute("COMMENT ON COLUMN chunks.embedding IS NULL")
    upgrade()
    assert main.column_model(db, "embedding") == f"{main.BASE_MODEL}@{main.BASE_REVISION}"
    assert {m for (m,) in db.execute("SELECT model FROM item_vectors")} == {
        f"{main.BASE_MODEL}@{main.BASE_REVISION}"
    }


def test_the_daily_load_upgrades_an_old_database_first(db, data_dir, monkeypatch):
    write_arxiv([paper("arxiv:2610.13672")], [chunk(0)])
    monkeypatch.setattr(main, "EMBED_URL", "")
    monkeypatch.setattr(main, "embed", lambda chunks: [unit(3) for _ in chunks])
    assert main.run_day(DAY) == []
    assert layout(db)["types"]["embedding"] == "halfvec"
    items = [i for (i,) in db.execute("SELECT item_id FROM item_vectors ORDER BY 1")]
    assert items == ["arxiv:1", "arxiv:2", "arxiv:2610.13672"]  # the old days' and the new one


def test_an_empty_database_without_the_models_name_takes_index_s_model(db, monkeypatch):
    monkeypatch.setattr(main, "LABEL", "rumi-embedder@20261204-test")
    db.execute("DELETE FROM chunks; COMMENT ON COLUMN chunks.embedding IS NULL")
    upgrade()
    assert main.column_model(db, "embedding") == "rumi-embedder@20261204-test"


def test_an_upgrade_behind_a_load_gives_up_changes_nothing_and_blocks_no_reader(db, monkeypatch):
    monkeypatch.setattr(main, "LOCK_TIMEOUT", "1s")
    before = layout(db)
    with psycopg.connect(TEST_DATABASE_URL, options=OPTIONS) as load:  # a load holds chunks
        load.execute("LOCK TABLE chunks IN ROW EXCLUSIVE MODE")
        result = {}

        def upgrade_meanwhile():
            start = time.perf_counter()
            try:
                upgrade()
            except psycopg.errors.LockNotAvailable:
                result["gave up after"] = time.perf_counter() - start

        thread = threading.Thread(target=upgrade_meanwhile)
        thread.start()
        time.sleep(0.3)  # the upgrade is waiting for chunks: items must not be locked by it
        with psycopg.connect(TEST_DATABASE_URL, options=f"{OPTIONS} -c lock_timeout=200") as reader:
            assert reader.execute("SELECT count(*) FROM items").fetchone()[0] == 2
        thread.join()
    assert result["gave up after"] < 3
    assert layout(db) == before  # the old layout, untouched
    upgrade()  # once the load has ended, it goes through
    assert layout(db)["types"]["embedding"] == "halfvec"


def test_the_schema_step_waits_for_a_load_without_locking_items_first(db, monkeypatch):
    upgrade()  # the current layout: only the schema step's locks are left
    monkeypatch.setattr(main, "LOCK_TIMEOUT", "1s")
    with psycopg.connect(TEST_DATABASE_URL, options=OPTIONS) as load:
        load.execute("LOCK TABLE chunks IN ROW EXCLUSIVE MODE")  # a load: chunks, then items
        result = {}

        def schema_meanwhile():
            try:
                upgrade()
            except psycopg.errors.LockNotAvailable:
                result["waited for chunks"] = True

        thread = threading.Thread(target=schema_meanwhile)
        thread.start()
        time.sleep(0.3)
        load.execute("SET lock_timeout = 200")
        load.execute("LOCK TABLE items IN ROW EXCLUSIVE MODE")  # not held by the schema step
        thread.join()
    assert result == {"waited for chunks": True}  # gave up on chunks: no deadlock to break
