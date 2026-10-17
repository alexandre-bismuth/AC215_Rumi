"""index: embed a day's chunks and load them, with their papers, into Postgres + pgvector.

Reads:  normalized/items/arxiv/<day>.jsonl, derived/chunks/<day>.jsonl
Writes: the items and chunks tables in Postgres, plus a run manifest
"""

import logging
import os
import time
from datetime import date
from pathlib import Path

import psycopg
import torch
from pgvector.psycopg import register_vector
from psycopg.types.json import Jsonb
from rumi_common import paths
from rumi_common.jsonl import read_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Chunk, Item
from sentence_transformers import SentenceTransformer

log = logging.getLogger("index")

# The embedding model, pinned to one revision so every run embeds the same way.
MODEL = "Qwen/Qwen3-Embedding-0.6B"
MODEL_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
DIMENSIONS = 1024
MAX_TOKENS = 512  # chunks are cut at 512 tokens of this model's tokenizer (Papers)
BATCH_SIZE = int(os.environ.get("EMBED_BATCH_SIZE", "16"))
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
    details      jsonb,                    -- authors, license, ... as in the Item record
    run_id       text NOT NULL
);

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
"""


def item_row(item: Item, day: date, run_id: str) -> tuple:
    details = item.details.model_dump(mode="json") if item.details else None
    categories = item.details.categories if item.details else []
    return (item.item_id, day, item.source, item.kind, item.title, item.text, item.url,
            item.published_at, categories, Jsonb(details), run_id)  # fmt: skip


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
    seconds = time.perf_counter() - start
    tokens = sum(c.n_tokens for c in chunks)
    log.info("embedded %d chunks (%d tokens) in %.0f s: %.1f chunks/s, %.0f tokens/s",
             len(chunks), tokens, seconds, len(chunks) / seconds, tokens / seconds)  # fmt: skip
    return list(vectors)


def run_day(day: date) -> None:
    run = Run("index", params={"day": day.isoformat(), "model": MODEL,
                               "model_revision": MODEL_REVISION, "dtype": "float32",
                               "dimensions": DIMENSIONS})  # fmt: skip
    items_path, chunks_path = paths.items_file("arxiv", day), paths.chunks_file(day)
    items = read_jsonl(items_path, Item)
    chunks = read_jsonl(chunks_path, Chunk)
    run.add_input(items_path)
    run.add_input(chunks_path)
    log.info("read %d items and %d chunks for %s", len(items), len(chunks), day)

    vectors = embed(chunks)  # slow, so done before opening the database transaction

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
                "INSERT INTO items VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                [item_row(i, day, run.run_id) for i in items],
            )
            cur.executemany(
                "INSERT INTO chunks (chunk_id, item_id, ord, section_path, text,"
                " text_for_embedding, embedding, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                [(c.chunk_id, c.item_id, c.ord, c.section_path, c.text, c.text_for_embedding, v,
                  run.run_id) for c, v in zip(chunks, vectors, strict=True)],
            )  # fmt: skip

    # The outputs are database rows, not files: each row carries this run's run_id.
    run.outputs.append({"table": "items", "records": len(items)})
    run.outputs.append({"table": "chunks", "records": len(chunks)})
    log.info("loaded %d items and %d chunks into Postgres", len(items), len(chunks))
    log.info("wrote %s", run.save())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the day to process, from .env
