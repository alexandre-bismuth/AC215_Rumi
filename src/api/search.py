"""/search: hybrid retrieval over the indexed chunks (Retrieval's router).

A query is embedded by the embed service (src/embed), then two searches run in Postgres, over one
pipeline day's chunks (the latest indexed, unless the request names another):
- vector: the chunks whose vectors are closest to the query's (pgvector, cosine distance);
- keyword: the chunks that contain the query's words (Postgres full-text search).
Their rankings are fused with reciprocal rank fusion (RRF): a chunk scores 1 / (60 + rank)
in each list it appears in, and the scores add up, so a chunk both searches found comes first.

Run as a script to search from the command line, with logs:
    uv run python search.py "how do language models handle long contexts?"
"""

import logging
import os
import sys
import time
from datetime import date, datetime
from pathlib import Path

import google.auth
import google.oauth2.credentials
import httpx
import psycopg
from fastapi import APIRouter
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

log = logging.getLogger("search")

# The embed service on a Cloud Run GPU: the same model and revision that embedded the chunks.
EMBED_URL = os.environ.get("EMBED_URL", "").rstrip("/")
EMBED_TIMEOUT = 120  # s: waking the service after it has scaled to zero takes ~45 s
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")
CANDIDATES = 50  # chunks each search passes to the fusion
RRF_K = 60  # RRF's usual constant: the higher, the less the very top ranks dominate

# Both searches and the fusion in one statement, over one day's papers.
# - day: the requested one, or the latest indexed (as /context-search and the digest use).
# - vector: <=> is cosine distance. At one day (~10k chunks) Postgres finds it faster to compare
#   every chunk exactly (EXPLAIN shows a Seq Scan, ~30 ms) than to use the HNSW index on
#   chunks.embedding; the index takes over as the table grows. With the index, the day filter
#   applies after the approximate search, which could leave fewer than 50 chunks of that day:
#   search() turns on pgvector's iterative scan, which keeps searching until it has enough.
# - keyword: plainto_tsquery stems the query's words and joins them with AND; replacing the ANDs
#   with ORs finds chunks with any of the words, and ts_rank_cd ranks those with more of them,
#   closer together, first. It has no IDF: frequent words count as much as rare ones.
SQL = """
WITH day_items AS (
    SELECT item_id FROM items
    WHERE day = (SELECT coalesce(%(day)s::date, max(day)) FROM items)
),
vector AS (
    SELECT chunk_id, RANK() OVER (ORDER BY embedding <=> %(vector)s::vector, chunk_id) AS r
    FROM chunks
    WHERE item_id IN (SELECT item_id FROM day_items)
    ORDER BY embedding <=> %(vector)s::vector, chunk_id
    LIMIT %(candidates)s
),
keyword AS (
    SELECT chunk_id, RANK() OVER (ORDER BY ts_rank_cd(tsv, q) DESC, chunk_id) AS r
    FROM chunks,
         CAST(replace(plainto_tsquery('english', %(text)s)::text, ' & ', ' | ') AS tsquery) q
    WHERE tsv @@ q AND item_id IN (SELECT item_id FROM day_items)
    ORDER BY ts_rank_cd(tsv, q) DESC, chunk_id
    LIMIT %(candidates)s
),
fused AS (
    SELECT chunk_id, sum(1.0 / (%(rrf_k)s + r)) AS score, array_agg(found_by ORDER BY found_by) AS found_by
    FROM (SELECT chunk_id, r, 'vector' AS found_by FROM vector
          UNION ALL
          SELECT chunk_id, r, 'keyword' FROM keyword) AS both_lists
    GROUP BY chunk_id
)
SELECT c.chunk_id, c.item_id, i.title, i.url, i.details -> 'authors' AS authors,
       i.published_at, c.section_path, c.text, f.score::float AS score, f.found_by
FROM fused f JOIN chunks c USING (chunk_id) JOIN items i USING (item_id)
ORDER BY f.score DESC, c.chunk_id
LIMIT %(limit)s
"""

router = APIRouter()


class Unavailable(Exception):
    """A service /search needs is not set up. main.py answers 503 with this message."""


class SearchRequest(BaseModel):
    """What to search for. Sent in the body, not the URL: URLs land in access logs (uvicorn's, and
    Cloud Run's once deployed), and a query can hold a user's own words."""

    q: str = Field(min_length=1, max_length=2000, description="What to search for")
    limit: int = Field(10, ge=1, le=CANDIDATES, description="At most this many chunks")
    day: date | None = Field(None, description="The pipeline day to search; default: the latest")


class Result(BaseModel):
    """One retrieved chunk, with the paper it comes from."""

    chunk_id: str  # "arxiv:2610.13672#c0007"
    item_id: str  # "arxiv:2610.13672"
    title: str
    url: str
    authors: list[str]
    published_at: datetime
    section_path: list[str]  # e.g. ["6 Experiments", "6.2 Main results"]
    text: str  # the passage, as shown to users
    score: float  # the RRF score: higher is better
    found_by: list[str]  # ["keyword"], ["vector"] or ["keyword", "vector"]


# An identity token for embed lasts 1 h; fetching one per query would add a call to Google.
_token = {"value": "", "expires": 0.0}


def embed_token() -> str:
    """An identity token for the embed service, which accepts only callers with the Invoker role."""
    if time.time() < _token["expires"]:
        return _token["value"]
    request = Request()
    credentials, _ = google.auth.default()
    if isinstance(credentials, google.oauth2.credentials.Credentials):
        # A teammate's own login (gcloud auth application-default login): its refresh also
        # returns an identity token.
        credentials.refresh(request)
        token = credentials.id_token
    else:
        # A service account: the embed-invoker key (GOOGLE_APPLICATION_CREDENTIALS).
        token = id_token.fetch_id_token(request, EMBED_URL)
    _token.update(value=token, expires=time.time() + 50 * 60)
    return token


def embed_query(text: str) -> list[float]:
    """The query's vector, with Qwen3's query instruction (chunks were embedded without it)."""
    if not EMBED_URL:
        raise Unavailable("EMBED_URL is not set: /search needs the embed service (README, Setup)")
    response = httpx.post(
        f"{EMBED_URL}/embed",
        json={"texts": [text], "kind": "query"},
        headers={"Authorization": f"Bearer {embed_token()}"},
        timeout=EMBED_TIMEOUT,
    )
    return response.raise_for_status().json()["vectors"][0]


def connect() -> psycopg.Connection:
    """A connection to the index; gives up after 5 s if the database is down.

    autocommit: we only read, so each statement ends on its own, and no transaction stays open
    while /context-search waits for the model.
    """
    password = Path(PASSWORD_FILE).read_text().strip()
    return psycopg.connect(DATABASE_URL, password=password, row_factory=dict_row,
                           connect_timeout=5, autocommit=True)  # fmt: skip


def search(text: str, limit: int = 10, day: date | None = None) -> list[Result]:
    """The chunks of one day's papers that best match the query, best first.

    day: the pipeline day to search; None means the latest indexed one.
    """
    start = time.perf_counter()
    vector = embed_query(text)
    embedded = time.perf_counter()

    with connect() as conn:
        # When Postgres uses the HNSW index, it returns at most ef_search rows (default 40):
        # raise it above CANDIDATES.
        conn.execute("SET hnsw.ef_search = 100")
        # And when the day filter leaves fewer, keep searching the index, in exact order.
        conn.execute("SET hnsw.iterative_scan = strict_order")
        params = {"vector": str(vector), "text": text, "day": day, "candidates": CANDIDATES,
                  "rrf_k": RRF_K, "limit": limit}  # fmt: skip
        results = [Result(**row) for row in conn.execute(SQL, params)]

    # The query's length, not its text: queries can hold a user's own words.
    log.info("query of %d characters: embedded in %.2f s, searched in %.3f s, %d results: %s",
             len(text), embedded - start, time.perf_counter() - embedded, len(results),
             [r.chunk_id for r in results])  # fmt: skip
    return results


@router.post("/search")
def search_route(request: SearchRequest) -> list[Result]:
    """The chunks of one day's papers that best match q, best first: vector and keyword search,
    fused with RRF."""
    return search(request.q, request.limit, request.day)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    query = sys.argv[1]
    print(f"query: {query}\n")
    for rank, r in enumerate(search(query), start=1):
        print(f"{rank}. {r.score:.4f} ({' + '.join(r.found_by)}) {r.item_id}: {r.title}")
        print(f"   {' > '.join(r.section_path)}")
        print(f"   {r.text[:300]}{'...' if len(r.text) > 300 else ''}\n")
