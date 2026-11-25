"""/search: the chunks closest to a user's research profile (Retrieval's router).

The profile is embedded by the embed service (src/embed) with the instruction the model was
trained with, then Postgres returns the chunks of one pipeline day (the latest indexed, unless the
request names another) whose vectors are closest to it (pgvector, cosine distance).

Vector only: on 556 held-out users, adding keyword search (fused with RRF) ranked their papers
worse (NDCG@5 0.856 vs 0.869). A profile is a paragraph, and matching its every word finds papers
that share common ones.

Run as a script to search from the command line, with logs:
    uv run python search.py "I study how language models handle long contexts."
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
# Without the GPU key, make app runs it on this machine's CPU instead, at http://embed:8080.
EMBED_URL = os.environ.get("EMBED_URL", "").rstrip("/")
EMBED_TIMEOUT = 120  # s: waking the service after it has scaled to zero takes ~45 s
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")
CANDIDATES = 50  # the most chunks one request can ask for

# One day's chunks, closest first.
# - day: the requested one, or the latest indexed (as /context-search and the digest use).
# - <=> is cosine distance, so 1 - distance is the cosine similarity. At one day (~10k chunks)
#   Postgres finds it faster to compare every chunk exactly (EXPLAIN shows a Seq Scan, ~30 ms)
#   than to use the HNSW index on chunks.embedding; the index takes over as the table grows. With
#   the index, the day filter applies after the approximate search, which could leave fewer chunks
#   of that day than asked: search() turns on pgvector's iterative scan, which keeps searching
#   until it has enough.
SQL = """
SELECT c.chunk_id, c.item_id, i.title, i.url, i.details -> 'authors' AS authors,
       i.published_at, c.section_path, c.text,
       (1 - (c.embedding <=> %(vector)s::vector))::float AS score
FROM chunks c JOIN items i USING (item_id)
WHERE c.item_id IN (SELECT item_id FROM items
                    WHERE day = (SELECT coalesce(%(day)s::date, max(day)) FROM items))
ORDER BY c.embedding <=> %(vector)s::vector, c.chunk_id
LIMIT %(limit)s
"""

router = APIRouter()


class Unavailable(Exception):
    """A service a route needs is not set up. main.py answers 503 with this message."""


class SearchRequest(BaseModel):
    """What to search for. Sent in the body, not the URL: URLs land in access logs (uvicorn's, and
    Cloud Run's once deployed), and a profile holds a user's own words."""

    q: str = Field(min_length=1, max_length=2000, description="A user's research profile")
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
    score: float  # cosine similarity to the profile: higher is better


# An identity token for embed lasts 1 h; fetching one per search would add a call to Google.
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


def embed_profile(text: str) -> list[float]:
    """The profile's vector, with the training instruction (chunks were embedded without one)."""
    if not EMBED_URL:
        raise Unavailable("EMBED_URL is not set: /search needs the embed service (README, Setup)")
    # Cloud Run (always https) accepts only callers with a token; the local service (http) needs none.
    local = EMBED_URL.startswith("http://")
    headers = {} if local else {"Authorization": f"Bearer {embed_token()}"}
    response = httpx.post(
        f"{EMBED_URL}/embed",
        json={"texts": [text], "kind": "profile"},
        headers=headers,
        timeout=EMBED_TIMEOUT,
    )
    return response.raise_for_status().json()["vectors"][0]


def connect() -> psycopg.Connection:
    """A connection to the index; gives up after 5 s if the database is down.

    autocommit: each statement ends on its own unless the caller opens a transaction (accounts.py
    does, for writes), and none stays open while /context-search waits for the model.
    """
    try:
        password = Path(PASSWORD_FILE).read_text().strip()
    except OSError as error:  # e.g. the API run outside Docker, without ../secrets mounted
        raise Unavailable(f"no database password: {error}") from None
    return psycopg.connect(DATABASE_URL, password=password, row_factory=dict_row,
                           connect_timeout=5, autocommit=True)  # fmt: skip


def search(text: str, limit: int = 10, day: date | None = None) -> list[Result]:
    """The chunks of one day's papers closest to the profile, best first.

    day: the pipeline day to search; None means the latest indexed one.
    """
    start = time.perf_counter()
    vector = embed_profile(text)
    embedded = time.perf_counter()

    with connect() as conn:
        # When Postgres uses the HNSW index, it returns at most ef_search rows (default 40):
        # raise it above CANDIDATES, the largest limit.
        conn.execute("SET hnsw.ef_search = 100")
        # And when the day filter leaves fewer, keep searching the index, in exact order.
        conn.execute("SET hnsw.iterative_scan = strict_order")
        params = {"vector": str(vector), "day": day, "limit": limit}
        results = [Result(**row) for row in conn.execute(SQL, params)]

    # The profile's length, not its text: it holds a user's own words.
    log.info("profile of %d characters: embedded in %.2f s, searched in %.3f s, %d results: %s",
             len(text), embedded - start, time.perf_counter() - embedded, len(results),
             [r.chunk_id for r in results])  # fmt: skip
    return results


@router.post("/search")
def search_route(request: SearchRequest) -> list[Result]:
    """The chunks of one day's papers closest to the profile q, best first."""
    return search(request.q, request.limit, request.day)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    profile = sys.argv[1]
    print(f"profile: {profile}\n")
    for rank, r in enumerate(search(profile), start=1):
        print(f"{rank}. {r.score:.4f} {r.item_id}: {r.title}")
        print(f"   {' > '.join(r.section_path)}")
        print(f"   {r.text[:300]}{'...' if len(r.text) > 300 else ''}\n")
