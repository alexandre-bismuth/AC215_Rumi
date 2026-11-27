"""index: embed a day's chunks and load them, with their papers, into Postgres + pgvector.

Reads:  normalized/items/arxiv/<day>.jsonl, derived/chunks/<day>.jsonl,
        derived/figures/<day>.jsonl
Writes: the items, chunks and figures tables in Postgres, plus a run manifest
"""

import logging
import os
import time
from datetime import date
from pathlib import Path

import google.auth
import google.oauth2.credentials
import httpx
import numpy as np
import psycopg
import torch
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb
from rumi_common import paths
from rumi_common.jsonl import read_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Chunk, Figure, Item
from sentence_transformers import SentenceTransformer

log = logging.getLogger("index")

# The embedding model, the one embed serves (its EMBED_MODEL and EMBED_MODEL_REVISION; by default
# the base model at a pinned revision), so every vector in the database comes from one model.
BASE_MODEL = "Qwen/Qwen3-Embedding-0.6B"
BASE_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MODEL = os.environ.get("EMBED_MODEL") or BASE_MODEL  # unset or empty: the base model
MODEL_REVISION = os.environ.get("EMBED_MODEL_REVISION") or BASE_REVISION
DIMENSIONS = 1024
MAX_TOKENS = 512  # chunks are cut at 512 tokens of this model's tokenizer (Papers)
BATCH_SIZE = int(os.environ.get("EMBED_BATCH_SIZE", "16"))
# The embed service (src/embed) on a Cloud Run GPU. Unset or empty: embed on this machine's CPU.
EMBED_URL = os.environ.get("EMBED_URL", "").rstrip("/")
REQUEST_SIZE = 256  # chunks per request: ~5 MB of vectors back, under Cloud Run's 32 MB
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
# The password is a file in ../secrets, mounted at /secrets (Cloud Run mounts it there in MS3).
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per paper: what the API shows (title, authors, abstract) and filters on.
CREATE TABLE IF NOT EXISTS items (
    item_id      text PRIMARY KEY,         -- "arxiv:2610.13672"
    day          date NOT NULL,            -- the pipeline day it came from; a re-run replaces it
    source       text NOT NULL,
    kind         text NOT NULL,
    title        text NOT NULL,
    abstract     text NOT NULL,
    url          text NOT NULL,
    published_at timestamptz NOT NULL,
    categories   text[] NOT NULL,          -- for "any of these categories" filters
    details      jsonb NOT NULL,           -- authors, license, ... as in the Item record; {{}} if none
    run_id       text NOT NULL
);
-- Tables made before details was required: fill its gaps, then require it.
UPDATE items SET details = '{{}}' WHERE details IS NULL;
ALTER TABLE items ALTER COLUMN details SET NOT NULL;
-- The API searches one day, the latest by default: max(day).
CREATE INDEX IF NOT EXISTS items_day ON items (day);

-- One row per chunk: the unit we search.
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id           text PRIMARY KEY,   -- "arxiv:2610.13672#c0007"
    item_id            text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord                int NOT NULL,
    section_path       text[] NOT NULL,
    text               text NOT NULL,
    text_for_embedding text NOT NULL,
    embedding          vector({DIMENSIONS}) NOT NULL,
    -- Keyword search: the stemmed words of the chunk's own text, without the title > section
    -- prefix, which only the vector side sees. Kept up to date by Postgres.
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    run_id             text NOT NULL
);

-- HNSW: approximate nearest neighbours by cosine distance. GIN: which chunks contain a word.
CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_item ON chunks (item_id);

-- One row per figure the paper page can show: every row has an image URL.
CREATE TABLE IF NOT EXISTS figures (
    figure_id text PRIMARY KEY,               -- "arxiv:2610.13672#fig3"
    item_id   text NOT NULL REFERENCES items ON DELETE CASCADE,
    number    int NOT NULL,                   -- 3 for Figure 3: the API shows the first ones
    caption   text,
    url       text NOT NULL,                  -- for now the image on arXiv
    run_id    text NOT NULL
);
CREATE INDEX IF NOT EXISTS figures_item ON figures (item_id);
"""


def item_row(item: Item, day: date, run_id: str) -> tuple:
    details = item.details.model_dump(mode="json") if item.details else {}
    categories = item.details.categories if item.details else []
    return (item.item_id, day, item.source, item.kind, item.title, item.text, item.url,
            item.published_at, categories, Jsonb(details), run_id)  # fmt: skip


def figure_rows(figures: list[Figure], run_id: str) -> list[tuple]:
    """The figures table's rows: only figures with a URL, since the page can show only those.
    Figures drawn inside the HTML or cropped from a PDF have only a file for now."""
    return [
        (f.figure_id, f.item_id, int(f.figure_id.rsplit("#fig", 1)[1]), f.caption, f.url, run_id)
        for f in figures
        if f.url
    ]


def embed_token() -> str:
    """An identity token for the embed service, which accepts only callers with the Invoker role."""
    request = Request()
    credentials, _ = google.auth.default()
    if isinstance(credentials, google.oauth2.credentials.Credentials):
        # A teammate's own login (gcloud auth application-default login): its refresh also
        # returns an identity token.
        credentials.refresh(request)
        return credentials.id_token
    # A service account: the embed-invoker key (GOOGLE_APPLICATION_CREDENTIALS), or on GCP the
    # service's own account.
    return id_token.fetch_id_token(request, EMBED_URL)


def add_token(request: httpx.Request) -> httpx.Request:
    """A fresh identity token on every request to embed: a token lasts 1 h, a day can take more."""
    request.headers["Authorization"] = f"Bearer {embed_token()}"
    return request


def call(client: httpx.Client, method: str, path: str, **kwargs) -> dict:
    """A request to the embed service, retried a few times if Cloud Run is briefly unavailable."""
    for attempt in range(1, 4):
        try:
            response = client.request(method, path, **kwargs)
            if response.status_code not in (429, 500, 502, 503, 504):
                return response.raise_for_status().json()
            log.warning("embed returned %d (attempt %d)", response.status_code, attempt)
        except httpx.TransportError as e:
            log.warning("embed unreachable: %s (attempt %d)", e, attempt)
        time.sleep(10 * attempt)
    raise RuntimeError(f"embed {path} failed 3 times")


def embed_remote(chunks: list[Chunk], client: httpx.Client) -> tuple[list, dict]:
    """One normalized vector per chunk, in the same order, from the embed service, plus its
    /health (device, dtype, code version) for the manifest."""
    start = time.perf_counter()
    # Also wakes the service: ~45 s when it has scaled to zero.
    health = call(client, "GET", "/health")
    log.info("embed ready in %.0f s: %s in %s on %s, code %s", time.perf_counter() - start,
             health["model"], health["dtype"], health["gpu"], health["git_commit"])  # fmt: skip
    # The vectors must all come from one model: the one the database's other days were embedded
    # with, and the one the API's queries go through (embed itself).
    if (health["model"], health["model_revision"]) != (MODEL, MODEL_REVISION):
        raise RuntimeError(
            f"embed serves {health['model']}@{health['model_revision']}, index expects "
            f"{MODEL}@{MODEL_REVISION}: set EMBED_MODEL and EMBED_MODEL_REVISION (embed's README)"
        )

    start = time.perf_counter()
    vectors = []
    for i in range(0, len(chunks), REQUEST_SIZE):
        body = {"texts": [c.text_for_embedding for c in chunks[i : i + REQUEST_SIZE]]}
        vectors += call(client, "POST", "/embed", json=body | {"kind": "document"})["vectors"]
        log.info("embedded %d/%d chunks", len(vectors), len(chunks))
    log_speed(chunks, time.perf_counter() - start)
    return list(np.array(vectors, dtype=np.float32)), health


def log_speed(chunks: list[Chunk], seconds: float) -> None:
    tokens = sum(c.n_tokens for c in chunks)
    log.info("embedded %d chunks (%d tokens) in %.0f s: %.1f chunks/s, %.0f tokens/s",
             len(chunks), tokens, seconds, len(chunks) / seconds, tokens / seconds)  # fmt: skip


def embed(chunks: list[Chunk]) -> list:
    """One normalized vector per chunk, in the same order, computed on CPU."""
    # float32, not the bfloat16 the model is saved in: most CPUs (Apple M1, many x86) have no
    # bfloat16 support, and PyTorch's fallback was ~500x slower in our tests.
    model = SentenceTransformer(
        MODEL, revision=MODEL_REVISION, device="cpu", model_kwargs={"dtype": torch.float32}
    )
    model.max_seq_length = MAX_TOKENS
    # Documents are embedded as they are; only queries get Qwen3's instruction prefix.
    start = time.perf_counter()
    vectors = model.encode(
        [c.text_for_embedding for c in chunks],
        batch_size=BATCH_SIZE,
        normalize_embeddings=True,  # unit length, so cosine distance = 1 - dot product
        show_progress_bar=True,
    )
    log_speed(chunks, time.perf_counter() - start)
    return list(vectors)


def run_day(day: date) -> None:
    run = Run("index", params={"day": day.isoformat(), "model": MODEL,
                               "model_revision": MODEL_REVISION, "dimensions": DIMENSIONS})  # fmt: skip
    items_path, chunks_path = paths.items_file("arxiv", day), paths.chunks_file(day)
    figures_path = paths.figures_file(day)
    items = read_jsonl(items_path, Item)
    chunks = read_jsonl(chunks_path, Chunk)
    figures = figure_rows(read_jsonl(figures_path, Figure), run.run_id)
    run.add_input(items_path)
    run.add_input(chunks_path)
    run.add_input(figures_path)
    log.info("read %d items, %d chunks and %d figures with a URL for %s",
             len(items), len(chunks), len(figures), day)  # fmt: skip

    # Slow, so done before opening the database transaction.
    if EMBED_URL:
        with httpx.Client(base_url=EMBED_URL, auth=add_token, timeout=600) as client:
            vectors, health = embed_remote(chunks, client)
        run.params["embedder"] = {"url": EMBED_URL, "device": health["device"],
                                  "gpu": health["gpu"], "code_version": health["git_commit"]}  # fmt: skip
        run.params["dtype"] = health["dtype"]
    else:
        vectors = embed(chunks)
        run.params["embedder"] = {"device": "cpu"}
        run.params["dtype"] = "float32"

    password = Path(PASSWORD_FILE).read_text().strip()
    with psycopg.connect(DATABASE_URL, password=password) as conn:
        conn.execute(SCHEMA)
        conn.commit()
        register_vector(conn)  # lets psycopg send numpy arrays as pgvector values
        # One transaction: readers see the old day or the new day, never half of it.
        with conn.transaction(), conn.cursor() as cur:
            # Replace the day (re-runs), and any of its papers loaded under another day.
            cur.execute("DELETE FROM items WHERE day = %s OR item_id = ANY(%s)",
                        (day, [i.item_id for i in items]))  # fmt: skip
            cur.executemany(
                "INSERT INTO items (item_id, day, source, kind, title, abstract, url, published_at,"
                " categories, details, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [item_row(i, day, run.run_id) for i in items],
            )
            cur.executemany(
                "INSERT INTO chunks (chunk_id, item_id, ord, section_path, text,"
                " text_for_embedding, embedding, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [(c.chunk_id, c.item_id, c.ord, c.section_path, c.text, c.text_for_embedding, v,
                  run.run_id) for c, v in zip(chunks, vectors, strict=True)],
            )  # fmt: skip
            # The day's old figures went with their items (ON DELETE CASCADE).
            cur.executemany(
                "INSERT INTO figures (figure_id, item_id, number, caption, url, run_id)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                figures,
            )

    # The outputs are database rows, not files: each row carries this run's run_id.
    run.outputs.append({"table": "items", "records": len(items)})
    run.outputs.append({"table": "chunks", "records": len(chunks)})
    run.outputs.append({"table": "figures", "records": len(figures)})
    log.info("loaded %d items, %d chunks and %d figures into Postgres",
             len(items), len(chunks), len(figures))  # fmt: skip
    log.info("wrote %s", run.save())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # not a line per request
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the day to process, from .env
