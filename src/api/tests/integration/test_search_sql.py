"""Tests for /search's SQL (one day's chunks, closest first, in two steps) on a real Postgres with
pgvector.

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
CREATE TABLE item_vectors (
    item_id   text NOT NULL REFERENCES items,
    model     text NOT NULL,
    day       date NOT NULL,
    embedding halfvec(3) NOT NULL,
    PRIMARY KEY (item_id, model)
);
"""
# Each item's vector, as index computes it: the mean of its chunks' vectors.
ITEM_VECTORS = """
INSERT INTO item_vectors
SELECT item_id, %s, day, avg(embedding) FROM chunks JOIN items USING (item_id)
WHERE item_id = ANY(%s) GROUP BY item_id, day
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
    """These chunks, and the item vectors of their items."""
    for chunk_id, vector, text in chunks:
        conn.execute(
            "INSERT INTO chunks VALUES (%s, %s, %s, %s, %s)",
            (chunk_id, chunk_id.split("#")[0], ["2 Method"], text, str(vector)),
        )
    conn.execute(ITEM_VECTORS, (search.EMBED_MODEL, list({c[0].split("#")[0] for c in chunks})))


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


def test_the_first_step_keeps_only_the_items_closest_by_their_vector(database, monkeypatch):
    # arxiv:2's mean vector is farther from the profile than arxiv:1's (0.57 against 0.79), though
    # one of its chunks is closer than two of arxiv:1's.
    with connect() as conn:
        conn.execute("INSERT INTO items VALUES ('arxiv:2', '2026-10-09', 'Another', 'u', now())")
        add_chunks(conn, [("arxiv:2#c0001", [0.8, 0.6, 0], "Accents"),
                          ("arxiv:2#c0002", [0, 0, 1], "Laundry")])  # fmt: skip
    assert "arxiv:2#c0001" in [r.chunk_id for r in search.search("I study accents.", limit=3)]
    monkeypatch.setattr(search, "ITEMS", 1)
    assert {r.item_id for r in search.search("I study accents.")} == {"arxiv:1"}


def test_item_vectors_of_another_model_are_not_compared(database):
    with connect() as conn:
        conn.execute("UPDATE item_vectors SET model = 'an older model'")
    assert search.search("I study accents.") == []


def test_a_day_whose_passages_are_gone_says_so(database):
    with connect() as conn:
        conn.execute("DELETE FROM chunks WHERE item_id = 'arxiv:0'")  # item and its vector stay
    client = TestClient(app)
    response = client.post("/search", json={"q": "accents", "day": "2026-10-08"})
    assert response.status_code == 404
    assert response.json()["detail"].startswith("The passages of 2026-10-08 are no longer kept")
    # A day with no items at all is simply empty.
    assert client.post("/search", json={"q": "accents", "day": "2026-10-07"}).json() == []
