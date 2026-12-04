"""run_day on a real Postgres with pgvector: the made-up day of day.py, loaded source by source.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set:
    docker run --rm -d -p 5433:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:0.8.5-pg17
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres uv run pytest
Everything is created in its own schema, dropped at the end.
"""

import os

import main
import numpy as np
import psycopg
import pytest
from day import DAY, NEWS, chunk, item, paper, write_arxiv, write_news
from psycopg.rows import dict_row
from rumi_common import paths

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")


@pytest.fixture
def db(monkeypatch):
    """The test database, in a schema of its own that main.connect() also uses. pgvector's
    types stay in public, where the extension lives."""
    options = "-c search_path=index_test,public"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS index_test CASCADE; CREATE SCHEMA index_test")
    monkeypatch.setattr(
        main, "connect", lambda: psycopg.connect(TEST_DATABASE_URL, options=options)
    )
    monkeypatch.setattr(main, "EMBED_URL", "")
    monkeypatch.setattr(main, "embed", lambda chunks: [np.full(main.DIMENSIONS, 1 / 32, dtype=np.float32)
                                                       for _ in chunks])  # fmt: skip
    # autocommit: a read here must not hold a lock that index's ALTER TABLE then waits for. A
    # lock index holds makes a read here fail after 2 s rather than wait.
    with psycopg.connect(TEST_DATABASE_URL, options=f"{options} -c lock_timeout=2000",
                         row_factory=dict_row, autocommit=True) as conn:  # fmt: skip
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA index_test CASCADE")


def rows_in(db, table: str, key: str) -> list[str]:
    return [r[key] for r in db.execute(f"SELECT {key} FROM {table} ORDER BY {key}")]


@needs_db
def test_both_sources_load_into_postgres(three_sources, db):
    assert main.run_day(DAY) == []
    rows = db.execute("SELECT item_id, source, kind, categories, details FROM items ORDER BY 1")
    assert [(r["item_id"], r["source"], r["kind"], r["categories"]) for r in rows] == [
        ("arxiv:2610.13672", "arxiv", "paper", ["cs.CL"]),
        ("arxiv:2610.13673", "arxiv", "paper", ["cs.CL"]),
        (NEWS, "labnews", "announcement", []),
    ]
    assert rows_in(db, "chunks", "chunk_id") == [
        *[chunk(n).chunk_id for n in range(3)],
        f"{NEWS}#c0000",
        f"{NEWS}#c0001",
    ]
    assert rows_in(db, "figures", "figure_id") == ["arxiv:2610.13672#fig1"]
    # Each chunk keeps what was embedded before its text, and each item one vector per model.
    assert {r["prefix"] for r in db.execute("SELECT prefix FROM chunks")} == {"A title > Intro"}
    rows = db.execute("SELECT item_id, model, day, embedding::text FROM item_vectors ORDER BY 1")
    assert [(r["item_id"], r["model"], r["day"]) for r in rows] == [
        ("arxiv:2610.13672", main.LABEL, DAY),  # the other paper has no chunks: no vector
        (NEWS, main.LABEL, DAY),
    ]


@needs_db
def test_running_one_sources_day_again_leaves_the_other_alone(three_sources, db):
    main.run_day(DAY)
    first_run = db.execute("SELECT run_id FROM items WHERE item_id = %s", (NEWS,)).fetchone()
    # arXiv's day again, with one paper fewer; labnews didn't write that day this time.
    write_arxiv([paper("arxiv:2610.13672")], [chunk(0)])
    paths.items_file("labnews", DAY).unlink()
    assert main.run_day(DAY) == []
    assert rows_in(db, "items", "item_id") == ["arxiv:2610.13672", NEWS]
    assert rows_in(db, "chunks", "chunk_id") == [chunk(0).chunk_id, f"{NEWS}#c0000",
                                                 f"{NEWS}#c0001"]  # fmt: skip
    again = db.execute("SELECT run_id FROM items WHERE item_id = %s", (NEWS,)).fetchone()
    assert again == first_run


@needs_db
def test_a_broken_source_keeps_no_other_source_out_of_postgres(three_sources, db):
    main.run_day(DAY)
    # labnews: a chunk whose item is missing. arXiv: the same chunk twice, which Postgres
    # refuses. Both keep their old rows.
    write_news([item(NEWS, "announcement")], [chunk(0, "labnews:gone")])
    write_arxiv([paper("arxiv:2610.13672")], [chunk(0), chunk(0)])
    assert main.run_day(DAY) == ["arxiv", "labnews"]
    assert rows_in(db, "items", "item_id") == ["arxiv:2610.13672", "arxiv:2610.13673", NEWS]
    # Once fixed, labnews loads its new day while arXiv still fails.
    write_news([item("labnews:another", "announcement")], [chunk(0, "labnews:another")])
    assert main.run_day(DAY) == ["arxiv"]
    assert rows_in(db, "items", "item_id") == ["arxiv:2610.13672", "arxiv:2610.13673",
                                               "labnews:another"]  # fmt: skip


@needs_db
def test_a_source_loaded_before_embed_fails_stays_loaded(three_sources, db, monkeypatch):
    seen = []

    def embed_arxiv_only(chunks):
        if NEWS in chunks[0].chunk_id:
            # What the API sees meanwhile: arXiv's new day, committed, and no lock in the way.
            seen.extend(rows_in(db, "items", "item_id"))
            raise RuntimeError("embed /embed failed 3 times")
        return [np.full(main.DIMENSIONS, 1 / 32, dtype=np.float32) for _ in chunks]

    monkeypatch.setattr(main, "embed", embed_arxiv_only)
    assert main.run_day(DAY) == ["labnews"]
    assert seen == ["arxiv:2610.13672", "arxiv:2610.13673"]
    assert rows_in(db, "items", "item_id") == ["arxiv:2610.13672", "arxiv:2610.13673"]


@needs_db
def test_each_item_marks_one_vote_passage_its_abstract_else_its_first(three_sources, db):
    # The lab's announcement has no Abstract section: its first chunk. One paper's second chunk is
    # its Abstract: that one, though it comes later.
    abstract = chunk(1).model_copy(
        update={"section_path": ["Abstract"], "text_for_embedding": "A title > Abstract\ntext 1"}
    )
    write_arxiv([paper("arxiv:2610.13672"), paper("arxiv:2610.13673")],
                [chunk(0), abstract, chunk(2)])  # fmt: skip
    assert main.run_day(DAY) == []
    marked = db.execute("SELECT item_id, chunk_id FROM chunks WHERE vote_passage ORDER BY 1")
    assert [(r["item_id"], r["chunk_id"]) for r in marked] == [
        ("arxiv:2610.13672", chunk(1).chunk_id),
        (NEWS, f"{NEWS}#c0000"),
    ]


@needs_db
def test_passages_since_is_the_oldest_of_the_newest_four_editions_with_papers(db):
    with main.connect() as conn:
        main.prepare(conn)
        conn.commit()
    insert = ("INSERT INTO items VALUES (%s, %s, 'arxiv', %s, 'T', 'A', 'u', now(), '{}', '{}',"
              " 'r')")  # fmt: skip
    for n, kind in enumerate(["paper", "paper", "paper", "announcement"]):
        db.execute(insert, (f"x:{n}", f"2026-11-0{n + 1}", kind))
    # 3 editions with papers (an announcement's doesn't count): every item keeps its chunks.
    assert db.execute("SELECT day FROM passages_since").fetchone()["day"] is None
    db.execute(insert, ("x:5", "2026-11-05", "paper"))
    assert str(db.execute("SELECT day FROM passages_since").fetchone()["day"]) == "2026-11-01"
    db.execute(insert, ("x:9", "2026-11-09", "paper"))
    assert str(db.execute("SELECT day FROM passages_since").fetchone()["day"]) == "2026-11-02"
