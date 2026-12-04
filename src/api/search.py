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

import functools
import logging
import os
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import google.auth
import google.oauth2.credentials
import httpx
from fastapi import APIRouter, Depends, HTTPException
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from pydantic import BaseModel, Field
from users import get_current_user

log = logging.getLogger("search")

# The embed service on a Cloud Run GPU: the same model and revision that embedded the chunks.
# Without the GPU key, make app runs it on this machine's CPU instead, at http://embed:8080.
EMBED_URL = os.environ.get("EMBED_URL", "").rstrip("/")
EMBED_TIMEOUT = 120  # s: waking the service after it has scaled to zero takes ~45 s
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")
CANDIDATES = 50  # the most chunks one request can ask for
# Connections kept open per API copy. Cloud SQL's db-f1-micro allows 25 in all, and a deploy runs
# two copies for a moment, beside index and teammates.
POOL_SIZE = 4
# The embedding model embed serves, as "model@revision", from the same settings as embed and
# index (empty means unset). A profile's stored vector is reused only while this is unchanged
# (search_client.py).
EMBED_MODEL = "{}@{}".format(
    os.environ.get("EMBED_MODEL") or "Qwen/Qwen3-Embedding-0.6B",
    os.environ.get("EMBED_MODEL_REVISION") or "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
)

# One day's chunks, closest first, every one compared exactly: there is no vector index (src/index).
# - day: the requested one, or the latest indexed (as /context-search and the digest use).
# - <=> is cosine distance, so 1 - distance is the cosine similarity. Vectors are half precision.
# - The day's items as an array, not IN (SELECT ...): with two days loaded, the planner read every
#   day's chunks for IN (34,000 blocks), and only the day's through chunks_item for the array
#   (16,000). tests/integration/test_search_sql.py fails if a search reads more than its day.
# - Not in two steps (the day's items closest by their item vector, then their chunks): keeping
#   every paper the front page picks took 89% of the example day's items and 50 to 67% of two days
#   of 450 (60 profiles), so no fixed share is safe; at those shares two steps were only about
#   twice as fast (4 days inside 0.6 GB: 15-20 ms against 29 ms at 1 CPU, 102 against 194 at 0.2).
SQL = """
SELECT c.chunk_id, c.item_id, i.title, i.url,
       coalesce(i.details -> 'authors', '[]') AS authors,
       i.published_at, c.section_path, c.text,
       (1 - (c.embedding <=> %(vector)s::halfvec))::float AS score
FROM chunks c JOIN items i USING (item_id)
WHERE c.item_id = ANY(ARRAY(SELECT item_id FROM items
                            WHERE day = (SELECT coalesce(%(day)s::date, max(day)) FROM items)))
ORDER BY c.embedding <=> %(vector)s::halfvec, c.chunk_id
LIMIT %(limit)s
"""

# The items whose passages are gone: those of the editions before the ones that keep all their
# chunks (index's view passages_since). Each keeps one chunk, its vote passage, for votes only.
PRUNED = "SELECT item_id FROM items WHERE day < (SELECT day FROM passages_since)"

# Whether a day's items have lost their passages, by the edition's age (not by whether a chunk is
# left: their vote passages are).
PASSAGES_GONE_SQL = """
SELECT EXISTS (SELECT FROM items WHERE day = %(day)s)
       AND coalesce(%(day)s::date < (SELECT day FROM passages_since), false) AS gone
"""

router = APIRouter(dependencies=[Depends(get_current_user)])  # sign-in required, as elsewhere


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
# The lock makes requests arriving together wait for one fetch instead of each making their own.
_token = {"value": "", "expires": 0.0}
_token_lock = threading.Lock()


def embed_token() -> str:
    """An identity token for the embed service, which accepts only callers with the Invoker role."""
    with _token_lock:
        if time.time() < _token["expires"]:
            return _token["value"]
        # At most 10 s per call to Google (google-auth waits 120 s by default).
        request = functools.partial(Request(), timeout=10)
        credentials, _ = google.auth.default()
        if isinstance(credentials, google.oauth2.credentials.Credentials):
            # A teammate's own login (gcloud auth application-default login): its refresh also
            # returns an identity token.
            credentials.refresh(request)
            token = credentials.id_token
        else:
            # A service account: the embed-invoker key (GOOGLE_APPLICATION_CREDENTIALS).
            token = id_token.fetch_id_token(request, EMBED_URL)
        if not token:  # never kept: every search would then fail for 50 minutes
            raise Unavailable("no identity token for the embed service")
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
    vectors = response.raise_for_status().json().get("vectors")
    if not (isinstance(vectors, list) and vectors and isinstance(vectors[0], list)):
        raise Unavailable("the embed service answered without a vector")
    return vectors[0]


_pool: ConnectionPool | None = None
_pool_lock = threading.Lock()  # two first requests at once make one pool


def connect():
    """A connection to the index, for one `with` block, at whose end it goes back to the pool.
    Waits up to 5 s when all are busy or the database is down (then a 503).

    The pool is made by the first call, which reads the password. Its connections are autocommit:
    each statement ends on its own unless the caller opens a transaction (accounts.py does, for
    writes). Each statement may run 10 s at most.
    """
    global _pool
    with _pool_lock:
        if _pool is None:
            try:
                password = Path(PASSWORD_FILE).read_text().strip()
            except OSError:  # e.g. the API run outside Docker, without ../secrets mounted
                raise Unavailable(f"no database password at {PASSWORD_FILE}") from None
            _pool = ConnectionPool(
                DATABASE_URL, min_size=1, max_size=POOL_SIZE, timeout=5, open=True,
                kwargs={"password": password, "row_factory": dict_row, "autocommit": True,
                        "connect_timeout": 5},
                configure=lambda conn: conn.execute("SET statement_timeout = '10s'"),
                check=ConnectionPool.check_connection,  # one dropped while idle is replaced
            )  # fmt: skip
    return _pool.connection()


def search(
    text: str, limit: int = 10, day: date | None = None, vector: list[float] | None = None
) -> list[Result]:
    """The chunks of one day's papers closest to the profile, best first.

    day: the pipeline day to search; None means the latest indexed one.
    vector: the profile's vector if it is stored already (search_client.py); else it is embedded.
    """
    start = time.perf_counter()
    vector = vector or embed_profile(text)
    embedded = time.perf_counter()

    with connect() as conn:
        params = {"vector": str(vector), "day": day, "limit": limit}
        results = [Result(**row) for row in conn.execute(SQL, params)]

    # The profile's length, not its text: it holds a user's own words.
    log.info("profile of %d characters: embedded in %.2f s, searched in %.3f s, %d results: %s",
             len(text), embedded - start, time.perf_counter() - embedded, len(results),
             [r.chunk_id for r in results])  # fmt: skip
    return results


@router.post("/search")
def search_route(request: SearchRequest) -> list[Result]:
    """The chunks of one day's papers closest to the profile q, best first. 404 for a day whose
    chunks are no longer kept, saying so."""
    if request.day and passages_gone(request.day):
        raise HTTPException(404, f"The passages of {request.day} are no longer kept: only the"
                                 " newest editions keep theirs.")  # fmt: skip
    return search(request.q, request.limit, request.day)


def passages_gone(day: date) -> bool:
    """Whether the day's items have lost their passages (PASSAGES_GONE_SQL)."""
    with connect() as conn:
        return conn.execute(PASSAGES_GONE_SQL, {"day": day}).fetchone()["gone"]


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    profile = sys.argv[1]
    print(f"profile: {profile}\n")
    for rank, r in enumerate(search(profile), start=1):
        print(f"{rank}. {r.score:.4f} {r.item_id}: {r.title}")
        print(f"   {' > '.join(r.section_path)}")
        print(f"   {r.text[:300]}{'...' if len(r.text) > 300 else ''}\n")
