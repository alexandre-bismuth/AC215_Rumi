"""Tests for /search's SQL (one day's chunks, closest first) on a real Postgres with pgvector.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set, e.g. with a throwaway container:
    docker run --rm -d --name rumi-test-db -e POSTGRES_PASSWORD=test -p 127.0.0.1:5433:5432 \\
        pgvector/pgvector:0.8.5-pg17
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres uv run pytest
Everything is created in its own schema, dropped at the end.
"""

import os
from datetime import date, timedelta

import home
import psycopg
import pytest
import search
import search_client
from fastapi.testclient import TestClient
from main import app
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
    embedding    halfvec(3) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
-- index's view: the oldest edition whose items keep all their chunks (NULL: every edition).
CREATE VIEW passages_since AS SELECT NULL::date AS day;
"""

# The profile's vector is [1, 0, 0]. c0001 points the same way, c0002 almost, c0003 and c0004 are
# at right angles (similarity 0, a tie the chunk id breaks). All four are from paper arxiv:1, of
# the latest day. Paper arxiv:0, of the day before, has a chunk that matches the profile perfectly,
# but a search covers one day only.
CHUNKS = [
    ("arxiv:1#c0001", [1, 0, 0], "Accent classification with DistilHuBERT"),
    ("arxiv:1#c0002", [0.9, 0.1, 0], "Speaker diarization benchmarks"),
    ("arxiv:1#c0003", [0, 1, 0], "A classification benchmark for code"),
    ("arxiv:1#c0004", [0, 0, 1], "Robots that fold laundry"),
    ("arxiv:0#c0001", [1, 0, 0], "Accent classification"),
]
PROFILE = [1.0, 0.0, 0.0]


def add_chunks(conn, chunks: list[tuple]) -> None:
    for chunk_id, vector, text in chunks:
        conn.execute(
            "INSERT INTO chunks VALUES (%s, %s, %s, %s, %s)",
            (chunk_id, chunk_id.split("#")[0], ["2 Method"], text, str(vector)),
        )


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
        add_chunks(conn, CHUNKS)
    monkeypatch.setattr(search, "embed_profile", lambda text: PROFILE)
    monkeypatch.setattr(search, "connect", connect)
    yield
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA search_test CASCADE")


def test_closest_chunks_come_first_with_their_cosine_similarity(database):
    results = search.search("I study accents.")
    assert [r.chunk_id for r in results] == [
        "arxiv:1#c0001", "arxiv:1#c0002", "arxiv:1#c0003", "arxiv:1#c0004"
    ]  # fmt: skip
    # Vectors are stored in half precision: scores agree to about 3 decimals.
    assert [r.score for r in results] == pytest.approx([1, 0.9 / (0.82**0.5), 0, 0], abs=1e-3)


def test_limit_cuts_the_list_and_results_carry_their_paper(database):
    [result] = search.search("I study accents.", limit=1)
    assert result.chunk_id == "arxiv:1#c0001"
    assert (result.item_id, result.title, result.url) == (
        "arxiv:1",
        "A paper",
        "https://arxiv.org/abs/1",
    )
    assert result.authors == ["A. Author"]
    assert result.section_path == ["2 Method"]


def test_a_search_covers_one_day_the_latest_by_default(database):
    latest = search.search("I study accents.")
    assert all(r.item_id == "arxiv:1" for r in latest)
    [older] = search.search("I study accents.", day=date(2026, 10, 8))
    assert (older.chunk_id, older.score) == ("arxiv:0#c0001", pytest.approx(1))
    assert search.search("I study accents.", day=date(2026, 10, 7)) == []


def test_a_paper_without_details_has_no_authors(database):
    with connect() as conn:
        conn.execute("UPDATE items SET details = NULL")
    assert search.search("I study accents.", limit=1)[0].authors == []


def test_a_stored_profile_vector_needs_no_embedding(database, monkeypatch):
    monkeypatch.setattr(search, "embed_profile", lambda text: pytest.fail("embedded again"))
    [result] = search.search("I study accents.", limit=1, vector=[0.0, 1.0, 0.0])
    assert result.chunk_id == "arxiv:1#c0003"


def test_the_detail_page_quotes_the_passage_closest_to_the_stored_profile(database):
    with connect() as conn:
        conn.execute(
            "CREATE TABLE profiles (user_id text, embedding vector(3), embedding_model text)"
        )
        conn.execute("INSERT INTO profiles VALUES ('uid-ada', '[0,1,0]', %s), "
                     "('uid-old', '[0,1,0]', 'an older model')", (search.EMBED_MODEL,))  # fmt: skip

        def closest(user_id):
            params = (user_id, search.EMBED_MODEL, "arxiv:1")
            return conn.execute(search_client.CLOSEST_SQL, params).fetchone()

        row = closest("uid-ada")
        assert (row["text"], row["score"]) == (
            "A classification benchmark for code",
            pytest.approx(1),
        )
        assert closest("uid-old") is None  # its vector is from another model
        assert closest("uid-grace") is None  # no profile
        passages_since("2026-10-10")  # arxiv:1's passages are gone: no reasons, though one is left
        assert closest("uid-ada") is None


def passages_since(day: str) -> None:
    with connect() as conn:
        conn.execute(f"CREATE OR REPLACE VIEW passages_since AS SELECT '{day}'::date AS day")


def test_a_day_whose_passages_are_gone_says_so(database):
    passages_since("2026-10-09")  # 2026-10-08's items keep only their vote passages
    client = TestClient(app)
    response = client.post("/search", json={"q": "accents", "day": "2026-10-08"})
    assert response.status_code == 404
    assert response.json()["detail"].startswith("The passages of 2026-10-08 are no longer kept")
    # A day with no items at all is simply empty.
    assert client.post("/search", json={"q": "accents", "day": "2026-10-07"}).json() == []


# Several days of 2,000 chunks each, with vectors as wide as index's (1024 half-precision numbers,
# kept in the row), so the planner weighs reading one day through chunks_item against reading the
# table. With IN (SELECT ...), two days were enough for it to read every day's chunks.
DAYS_SCHEMA = """
DROP SCHEMA IF EXISTS blocks_test CASCADE;
CREATE SCHEMA blocks_test;
SET search_path = blocks_test, public;
CREATE TABLE items (item_id text PRIMARY KEY, day date NOT NULL, title text NOT NULL,
                    url text NOT NULL, published_at timestamptz NOT NULL, details jsonb);
CREATE INDEX items_day ON items (day);
CREATE TABLE chunks (chunk_id text PRIMARY KEY, item_id text NOT NULL REFERENCES items,
                     ord int NOT NULL, section_path text[] NOT NULL, text text NOT NULL,
                     embedding halfvec(1024) NOT NULL);
ALTER TABLE chunks ALTER COLUMN embedding SET STORAGE PLAIN;
CREATE INDEX chunks_item ON chunks (item_id);
CREATE TABLE item_topics (topic_id text, item_id text, score real, PRIMARY KEY (topic_id, item_id));
INSERT INTO items
SELECT 'x:' || d || '.' || n, date '2026-11-01' + d, 'A paper', 'u', now(), '{}'
FROM generate_series(1, DAYS) d, generate_series(1, 20) n;
INSERT INTO chunks
SELECT i.item_id || '#c' || k, i.item_id, k, '{}', 'text',
       -- k in the WHERE makes it run for each row: one random vector per chunk
       (SELECT array_agg(random()) FROM generate_series(1, 1024) WHERE k > 0)::halfvec(1024)
FROM items i, generate_series(1, 100) k;
ANALYZE items; ANALYZE chunks;
"""


def blocks(conn, query: str, params: dict) -> int:
    """The blocks a query touched (read or found in memory), from EXPLAIN (ANALYZE, BUFFERS)."""
    plan = conn.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON) " + query, params).fetchone()
    top = plan["QUERY PLAN"][0]["Plan"]
    return top.get("Shared Hit Blocks", 0) + top.get("Shared Read Blocks", 0)


@pytest.mark.parametrize("days", [2, 4])
def test_a_search_and_a_topic_read_one_days_chunks_whatever_the_days_loaded(days):
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True, row_factory=dict_row) as conn:
        conn.execute(DAYS_SCHEMA.replace("DAYS", str(days)))  # several statements: no parameters
        query = "SELECT pg_relation_size('chunks') / current_setting('block_size')::int AS pages"
        one_day = conn.execute(query).fetchone()["pages"] / days
        vector = str([1.0] + [0.0] * 1023)
        search_blocks = blocks(conn, search.SQL, {"vector": vector, "day": None, "limit": 50})
        topic = {"topic": "t", "vector": vector, "day": date(2026, 11, 1) + timedelta(days=days),
                 "keep": 50}  # fmt: skip
        topic_blocks = blocks(conn, home.TAG_AREA_SQL, topic)
        conn.execute("DROP SCHEMA blocks_test CASCADE")
    assert search_blocks < 1.5 * one_day and topic_blocks < 1.5 * one_day
