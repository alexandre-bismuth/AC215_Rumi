"""Tests for /search's SQL (the two searches and their fusion) on a real Postgres with pgvector.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set, e.g. with a throwaway container:
    docker run --rm -d --name rumi-test-db -e POSTGRES_PASSWORD=test -p 127.0.0.1:5433:5432 \\
        pgvector/pgvector:0.8.5-pg17
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres uv run pytest
Everything is created in its own schema, dropped at the end.
"""

import os
from datetime import date

import psycopg
import pytest
import search
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")

# The columns /search reads, as src/index creates them, with 3-dimensional vectors.
SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;
DROP SCHEMA IF EXISTS search_test CASCADE;
CREATE SCHEMA search_test;
SET search_path = search_test, public;
CREATE TABLE items (
    item_id      text PRIMARY KEY,
    day          date NOT NULL,
    title        text NOT NULL,
    url          text NOT NULL,
    published_at timestamptz NOT NULL,
    details      jsonb
);
CREATE TABLE chunks (
    chunk_id     text PRIMARY KEY,
    item_id      text NOT NULL REFERENCES items,
    section_path text[] NOT NULL,
    text         text NOT NULL,
    embedding    vector(3) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
"""

# The query's vector is [1, 0, 0] and its text "accent classification". With 2 candidates per
# search:
# - c0001 is closest to the query and has both words: first in both lists;
# - c0002 is second closest but has neither word: vector only, rank 2;
# - c0003 is far from the query but has one of the words: keyword only, rank 2;
# - c0004 is far and has neither: in no list.
# All four are from paper arxiv:1, of the latest day. Paper arxiv:0, of the day before, has a chunk
# that matches the query perfectly, but a search covers one day only.
CHUNKS = [
    ("arxiv:1#c0001", [1, 0, 0], "Accent classification with DistilHuBERT"),
    ("arxiv:1#c0002", [0.9, 0.1, 0], "Speaker diarization benchmarks"),
    ("arxiv:1#c0003", [0, 1, 0], "A classification benchmark for code"),
    ("arxiv:1#c0004", [0, 0, 1], "Robots that fold laundry"),
    ("arxiv:0#c0001", [1, 0, 0], "Accent classification"),
]
QUERY = [1.0, 0.0, 0.0]


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    options = "-c search_path=search_test,public"
    return psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=options
    )


@pytest.fixture
def database(monkeypatch):
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(SCHEMA)
        for item_id, day in [("arxiv:1", "2026-10-09"), ("arxiv:0", "2026-10-08")]:
            conn.execute(
                "INSERT INTO items VALUES (%s, %s, 'A paper', %s, %s, '{\"authors\": [\"A. Author\"]}')",
                (item_id, day, f"https://arxiv.org/abs/{item_id[6:]}", day),
            )
        for chunk_id, vector, text in CHUNKS:
            conn.execute(
                "INSERT INTO chunks VALUES (%s, %s, %s, %s, %s)",
                (chunk_id, chunk_id.split("#")[0], ["2 Method"], text, str(vector)),
            )
    monkeypatch.setattr(search, "embed_query", lambda text: QUERY)
    monkeypatch.setattr(search, "CANDIDATES", 2)
    monkeypatch.setattr(search, "connect", connect)
    yield
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA search_test CASCADE")


def test_fusion_puts_what_both_searches_found_first(database):
    results = search.search("accent classification")
    # c0002 and c0003 tie at 1 / (60 + 2): the chunk id breaks the tie. c0004 is in no list.
    assert [r.chunk_id for r in results] == ["arxiv:1#c0001", "arxiv:1#c0002", "arxiv:1#c0003"]
    assert [r.found_by for r in results] == [["keyword", "vector"], ["vector"], ["keyword"]]
    assert [r.score for r in results] == pytest.approx([2 / 61, 1 / 62, 1 / 62])


def test_keyword_search_finds_any_of_the_words_after_stemming(database):
    # "accents" stems to "accent"; c0001 has it, and c0003 has neither word of this query.
    found_by = {r.chunk_id: r.found_by for r in search.search("accents")}
    assert found_by == {"arxiv:1#c0001": ["keyword", "vector"], "arxiv:1#c0002": ["vector"]}


def test_a_query_of_stop_words_only_still_gets_vector_results(database):
    # plainto_tsquery drops "the" and "of", leaving an empty query that matches nothing.
    results = search.search("the of")
    assert [r.chunk_id for r in results] == ["arxiv:1#c0001", "arxiv:1#c0002"]
    assert all(r.found_by == ["vector"] for r in results)


def test_limit_cuts_the_fused_list_and_results_carry_their_paper(database):
    [result] = search.search("accent classification", limit=1)
    assert result.chunk_id == "arxiv:1#c0001"
    assert (result.item_id, result.title, result.url) == (
        "arxiv:1",
        "A paper",
        "https://arxiv.org/abs/1",
    )
    assert result.authors == ["A. Author"]
    assert result.section_path == ["2 Method"]


def test_a_search_covers_one_day_the_latest_by_default(database):
    latest = search.search("accent classification")
    assert all(r.item_id == "arxiv:1" for r in latest)
    [older] = search.search("accent classification", day=date(2026, 10, 8))
    assert (older.chunk_id, older.found_by) == ("arxiv:0#c0001", ["keyword", "vector"])
    assert search.search("accent classification", day=date(2026, 10, 7)) == []
