"""index: embed a day's chunks and load them, with their items, into Postgres + pgvector.

Reads:  normalized/items/<source>/<day>.jsonl, derived/chunks/<source>/<day>.jsonl and
        derived/figures/<source>/<day>.jsonl, for every source that wrote items that day and
        every paper source (links.PAPER_SOURCES)
Writes: the items, chunks, item_vectors and figures tables in Postgres, each source's chunk
        vectors in derived/vectors/<source>/<day>.npz, plus a run manifest

The items here are the ones with their own page (STANDALONE_KINDS): papers, announcements. A new
source needs no change here: it writes the three files (chunks and figures empty if it has
none), and this step loads them. Posts about these items are load_posts's.

Re-running a day replaces each source's items of that day, with their chunks and figures, in one
transaction, right after its chunks are embedded, or read back from their vectors file when it was
written for the same texts and model: loading a day again then needs no GPU. One source's bad or
missing file doesn't keep the others out: the run loads the rest, then fails.

    python main.py               # the day in RUMI_DAY
    python main.py --reembed     # every stored chunk again, with the model in EMBED_MODEL, into
                                 # a side table (chunk_vectors_next); the live vectors untouched
    python main.py --switch      # swap the two: the new vectors go live in one transaction,
                                 # with the item vectors recomputed from them
    python main.py --upgrade     # only bring an older database to the current layout (README)
    python main.py --prune       # delete the chunks of editions older than the newest 4 with
                                 # papers, but each item's vote passage (the daily run)

Changing the model: --reembed through an embed serving the new model, then --switch, at the same
time as embed's traffic and the API's model move (embed's README). Going back is the same with the
previous model.
"""

import argparse
import hashlib
import logging
import os
import sys
import time
import zipfile
from datetime import date, datetime
from pathlib import Path

import google.auth
import google.auth.exceptions
import google.oauth2.credentials
import httpx
import numpy as np
import psycopg
import torch
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.types.json import Jsonb
from rumi_common import paths
from rumi_common.days import EASTERN
from rumi_common.jsonl import read_jsonl
from rumi_common.links import PAPER_SOURCES
from rumi_common.manifest import Run
from rumi_common.schemas import STANDALONE_KINDS, Chunk, Figure, Item, PaperDetails
from sentence_transformers import SentenceTransformer

log = logging.getLogger("index")

# The embedding model, the one embed serves (its EMBED_MODEL and EMBED_MODEL_REVISION; by default
# the base model at a pinned revision), so every vector in the database comes from one model.
BASE_MODEL = "Qwen/Qwen3-Embedding-0.6B"
BASE_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MODEL = os.environ.get("EMBED_MODEL") or BASE_MODEL  # unset or empty: the base model
MODEL_REVISION = os.environ.get("EMBED_MODEL_REVISION") or BASE_REVISION
# How a vector column names its model, in a comment on the column: the same "model@revision" as
# the API's search.EMBED_MODEL. A comment stays with its column when the column is renamed.
LABEL = f"{MODEL}@{MODEL_REVISION}"
DIMENSIONS = 1024
MAX_TOKENS = 512  # chunks are cut at 512 tokens of this model's tokenizer (Papers)
KEEP_EDITIONS = 4  # editions with papers whose items keep all their chunks (the bucket keeps all)
BATCH_SIZE = int(os.environ.get("EMBED_BATCH_SIZE", "16"))
# The embed service (src/embed) on a Cloud Run GPU. Unset or empty: embed on this machine's CPU.
EMBED_URL = os.environ.get("EMBED_URL", "").rstrip("/")
REQUEST_SIZE = 256  # chunks per request: ~5 MB of vectors back, under Cloud Run's 32 MB
DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
# The password is a file in ../secrets, mounted at /secrets (Cloud Run mounts it there in MS3).
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")

SCHEMA = f"""
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per paper or announcement: what the API shows (title, authors, abstract) and filters on.
CREATE TABLE IF NOT EXISTS items (
    item_id      text PRIMARY KEY,         -- "arxiv:2610.13672"
    day          date NOT NULL,            -- the pipeline day it came from; a re-run replaces it
    source       text NOT NULL,
    kind         text NOT NULL,
    title        text NOT NULL,
    abstract     text NOT NULL,
    url          text NOT NULL,
    published_at timestamptz NOT NULL,
    categories   text[] NOT NULL,          -- a paper's, for category filters; {{}} if none
    details      jsonb NOT NULL,           -- authors, license, ... as in the Item record; {{}} if none
    run_id       text NOT NULL
);
-- Tables made before details was required: fill its gaps, then require it. Only then: the ALTER
-- would otherwise lock items against every reader on every run.
DO $$ BEGIN
  IF EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'items'::regclass AND attname = 'details'
             AND NOT attnotnull) THEN
    UPDATE items SET details = '{{}}' WHERE details IS NULL;
    ALTER TABLE items ALTER COLUMN details SET NOT NULL;
  END IF;
END $$;
-- The API searches one day, the latest by default: max(day).
CREATE INDEX IF NOT EXISTS items_day ON items (day);

-- One row per chunk (a passage): what an item's page, its chat and search quote.
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id     text PRIMARY KEY,         -- "arxiv:2610.13672#c0007"
    item_id      text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord          int NOT NULL,
    section_path text[] NOT NULL,
    text         text NOT NULL,
    -- What was embedded before the text, "<title> > <section path>": the embedded text is
    -- prefix, a line break, then text. NULL: the text alone was embedded.
    prefix       text,
    -- Half precision: half the size, the same ranking (README). Kept in the row itself (PLAIN,
    -- set by plain_storage), not in a separate TOAST table that every comparison would also read.
    embedding    halfvec({DIMENSIONS}) NOT NULL,
    -- Keyword search: the stemmed words of the chunk's own text, without the title > section
    -- prefix, which only the vector side sees. Kept up to date by Postgres.
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    -- The item's chunk that stands for it in a reader's votes (the API's VOTE_MEANS): its Abstract
    -- chunk, else its first (VOTE_PASSAGES). Kept for good: --prune deletes the others.
    vote_passage boolean NOT NULL DEFAULT false,
    run_id       text NOT NULL
);

-- No vector index: a search compares one day's chunks exactly (README). GIN: which chunks
-- contain a word.
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_item ON chunks (item_id);

-- One vector per item and model: the mean of its chunks' vectors. Kept when the chunks are
-- deleted, so an older item can still be related; the model's name on each row, so a
-- row of another model is never compared with this one's.
CREATE TABLE IF NOT EXISTS item_vectors (
    item_id   text NOT NULL REFERENCES items ON DELETE CASCADE,
    model     text NOT NULL,               -- "model@revision", as chunks.embedding's comment
    day       date NOT NULL,               -- the item's, so a query over days needs no join
    embedding halfvec({DIMENSIONS}) NOT NULL,
    PRIMARY KEY (item_id, model)
);
CREATE INDEX IF NOT EXISTS item_vectors_day ON item_vectors (day);

-- The vectors of a model being changed to (--reembed), or of the one before (after --switch, for
-- going back): a table of its own, so chunks' rows are never updated by a re-embed. Its model's
-- name is on its column, as on chunks.embedding.
CREATE TABLE IF NOT EXISTS chunk_vectors_next (
    chunk_id  text PRIMARY KEY REFERENCES chunks ON DELETE CASCADE,
    embedding halfvec({DIMENSIONS}) NOT NULL
);

-- The oldest edition whose items keep all their chunks: the newest KEEP_EDITIONS with papers.
-- NULL while fewer have papers, when every item keeps them. Older items keep their vote passage
-- only (index --prune). The API reads it to tell an item whose passages are gone. Created only when
-- missing: replacing it locks it against the API on every run (drop it to change it).
DO $$ BEGIN
  IF to_regclass('passages_since') IS NULL THEN
    CREATE VIEW passages_since AS
    SELECT CASE WHEN count(*) = {KEEP_EDITIONS} THEN min(day) END AS day
    FROM (SELECT DISTINCT day FROM items WHERE kind = 'paper' ORDER BY day DESC
          LIMIT {KEEP_EDITIONS}) AS newest;
  END IF;
END $$;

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
    # Paper fields come from a paper's details only: an announcement has none.
    categories = item.details.categories if isinstance(item.details, PaperDetails) else []
    return (item.item_id, day, item.source, item.kind, item.title, item.text, item.url,
            item.published_at, categories, Jsonb(details), run_id)  # fmt: skip


def figure_rows(figures: list[Figure], run_id: str) -> list[tuple]:
    """The figures table's rows: only figures with a URL, since the page can show only those.
    Figures drawn inside the HTML or cropped from a PDF have only a file for now."""
    rows = []
    for f in figures:
        # "<item_id>#fig3": 3. The id names its item, so a source can't replace another's figure.
        prefix = f"{f.item_id}#fig"
        number = f.figure_id.removeprefix(prefix)
        if not f.figure_id.startswith(prefix) or not number.isdigit():
            raise ValueError(f"figure {f.figure_id} isn't named <item_id>#fig<number>")
        if f.url:
            rows.append((f.figure_id, f.item_id, int(number), f.caption, f.url, run_id))
    return rows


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


def check_embed(client: httpx.Client) -> dict:
    """embed's /health, once it answers, if it serves MODEL at MODEL_REVISION."""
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
    return health


def embed_remote(chunks: list[Chunk], client: httpx.Client) -> tuple[list, dict]:
    """One normalized vector per chunk, in the same order, from the embed service, plus its
    /health (device, dtype, code version) for the manifest."""
    health = check_embed(client)
    start = time.perf_counter()
    vectors = []
    for i in range(0, len(chunks), REQUEST_SIZE):
        body = {"texts": [c.text_for_embedding for c in chunks[i : i + REQUEST_SIZE]]}
        got = call(client, "POST", "/embed", json=body | {"kind": "document"})["vectors"]
        # Made arrays at once, 4 KB a vector: the lists received take 40 KB a vector, which
        # for 112,005 chunks (12/08) passed index's 4 GiB.
        vectors += list(np.array(got, dtype=np.float32))
        log.info("embedded %d/%d chunks", len(vectors), len(chunks))
    log_speed(chunks, time.perf_counter() - start)
    return vectors, health


def log_speed(chunks: list[Chunk], seconds: float) -> None:
    tokens = sum(c.n_tokens for c in chunks)
    log.info("embedded %d chunks (%d tokens) in %.0f s: %.1f chunks/s, %.0f tokens/s",
             len(chunks), tokens, seconds, len(chunks) / seconds, tokens / seconds)  # fmt: skip


def cpu_model() -> SentenceTransformer:
    # float32, not the bfloat16 the model is saved in: most CPUs (Apple M1, many x86) have no
    # bfloat16 support, and PyTorch's fallback was ~500x slower in our tests.
    model = SentenceTransformer(
        MODEL, revision=MODEL_REVISION, device="cpu", model_kwargs={"dtype": torch.float32}
    )
    model.max_seq_length = MAX_TOKENS
    return model


def embed(chunks: list[Chunk]) -> list:
    """One normalized vector per chunk, in the same order, computed on CPU."""
    model = cpu_model()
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


NEXT = "chunk_vectors_next"
COLUMN_LABEL = """
SELECT col_description(attrelid, attnum) FROM pg_attribute
WHERE attrelid = to_regclass(%s) AND attname = %s AND NOT attisdropped
"""


def column_model(conn, column: str, table: str = "chunks") -> str | None:
    """The model a vector column holds (its comment); None if unnamed or missing."""
    row = conn.execute(COLUMN_LABEL, (table, column)).fetchone()
    return row[0] if row else None


def name_column_model(conn, column: str, label: str, table: str = "chunks") -> None:
    # COMMENT takes no query parameters, so the label is quoted as a literal here.
    query = sql.SQL("COMMENT ON COLUMN {}.{} IS {}")
    conn.execute(query.format(sql.Identifier(table), sql.Identifier(column), sql.Literal(label)))


class OtherLiveModel(RuntimeError):
    """The live vectors come from another model than the one index is set to."""


EMPTY = "SELECT NOT EXISTS (SELECT FROM chunks)"


def live_model(conn) -> str:
    """The model of the live vectors, naming it if unnamed: index's model for an empty table (the
    first day indexed names it), the base model's for vectors from before the names."""
    live = column_model(conn, "embedding")
    if live is None:
        empty = conn.execute(EMPTY).fetchone()[0]
        live = LABEL if empty else f"{BASE_MODEL}@{BASE_REVISION}"
        name_column_model(conn, "embedding", live)
    return live


def check_live_model(conn) -> None:
    """Stop before a day's vectors would join live vectors of another model."""
    live = live_model(conn)
    if live != LABEL:
        raise OtherLiveModel(
            f"the database's vectors come from {live}, index is set to {LABEL}: set EMBED_MODEL "
            "and EMBED_MODEL_REVISION to the live model (embed's README)"
        )


COLUMN_TYPES = """
SELECT a.attname, t.typname FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
WHERE a.attrelid = 'chunks'::regclass AND a.attnum > 0 AND NOT a.attisdropped
"""

# A database made before half precision and item vectors: chunks.text_for_embedding held the
# whole embedded text, and the vectors were full precision with an HNSW index. The prefix is
# what text_for_embedding held before "\n" + text; a chunk whose text alone was embedded (the
# example day's placeholder text) gets none.
SPLIT = """
CASE WHEN right(text_for_embedding, length(text) + 1) = E'\\n' || text
     THEN left(text_for_embedding, length(text_for_embedding) - length(text) - 1) END
"""
UNSPLIT = """
SELECT count(*) FROM chunks
WHERE right(text_for_embedding, length(text) + 1) <> E'\\n' || text AND text_for_embedding <> text
"""


# The vector columns not yet kept in the row. Set apart from CREATE TABLE and ADD COLUMN, which
# take STORAGE only from Postgres 16; ALTER takes it on any version and changes only the catalog.
NOT_PLAIN = """
SELECT attname FROM pg_attribute
WHERE attrelid = 'chunks'::regclass AND attname = 'embedding' AND NOT attisdropped
  AND attstorage <> 'p'
"""


def plain_storage(conn) -> None:
    """Keep the vectors in the row: a new table's."""
    for (column,) in conn.execute(NOT_PLAIN).fetchall():
        conn.execute(f"ALTER TABLE chunks ALTER COLUMN {column} SET STORAGE PLAIN")


def upgrade(conn) -> None:
    """Bring a database made before item vectors to the layout of SCHEMA, keeping every row. One
    transaction: it is done whole or not at all, and a second run finds nothing to do and only
    reads the catalog. Searches wait for its lock on chunks while the table is rewritten (README)."""
    plain_storage(conn)
    types = dict(conn.execute(COLUMN_TYPES).fetchall())
    old = "text_for_embedding" in types or "vector" in types.values()
    if not old and "vote_passage" in types:
        return
    with conn.transaction():
        conn.execute("LOCK TABLE chunks IN ACCESS EXCLUSIVE MODE")
        changes = []
        if "vote_passage" not in types:
            changes.append("ADD COLUMN vote_passage boolean NOT NULL DEFAULT false")
        if "text_for_embedding" in types:
            # Dropped only if every chunk's embedded text can be rebuilt from prefix and text.
            if unsplit := conn.execute(UNSPLIT).fetchone()[0]:
                raise RuntimeError(
                    f"nothing upgraded: {unsplit} passages' text_for_embedding is neither their text"
                    " nor a prefix, a line break and their text, so it can't be rebuilt. Index their"
                    " days again (RUMI_DAY), or delete them, then run --upgrade again"
                )
            conn.execute("ALTER TABLE chunks ADD COLUMN prefix text")
            changes += [f"ALTER COLUMN prefix TYPE text USING {SPLIT}",
                        "DROP COLUMN text_for_embedding"]  # fmt: skip
        conn.execute("DROP INDEX IF EXISTS chunks_embedding")  # HNSW on the full-precision vectors
        if types.get("embedding") == "vector":
            half = f"halfvec({DIMENSIONS})"
            # A new type takes its default storage: kept in the row again, in this statement.
            changes += [f"ALTER COLUMN embedding TYPE {half} USING embedding::{half}",
                        "ALTER COLUMN embedding SET STORAGE PLAIN"]  # fmt: skip
        if "embedding_next" in types:  # a re-embed of the old layout: run --reembed again
            changes.append("DROP COLUMN embedding_next")
            log.warning(
                "a re-embed's vectors in chunks.embedding_next were dropped: run --reembed again"
            )
        # One statement, so the table is rewritten once, without the dropped column's bytes;
        # the column comments (the models' names) stay.
        conn.execute(f"ALTER TABLE chunks {', '.join(changes)}")
        if "vote_passage" not in types:
            conn.execute(ALL_VOTE_PASSAGES)
        if old:  # every item still has all its chunks: their mean is its vector
            save_item_vectors(conn, live_model(conn))
    log.info("database upgraded: half-precision chunk vectors, no HNSW index, item vectors")


# Each item's vote passage: its Abstract chunk, else its first, as the votes were tested with. The
# only place the rule is written: the API's VOTE_MEANS reads the flag, and --prune keeps it.
# {items}: these items' chunks (a load), or every chunk (an upgrade). Two statements, not one
# with "IS NULL OR": with the OR, the planner read the whole table for one day's items (76,202
# blocks at 4 editions).
_VOTE_PASSAGES = """
UPDATE chunks SET vote_passage = true
WHERE chunk_id IN (SELECT DISTINCT ON (item_id) chunk_id FROM chunks {items}
                   ORDER BY item_id, (section_path[1] ILIKE 'abstract') IS TRUE DESC, ord)
"""
VOTE_PASSAGES = _VOTE_PASSAGES.format(items="WHERE item_id = ANY(%(items)s)")
ALL_VOTE_PASSAGES = _VOTE_PASSAGES.format(items="")


# Each item's vector for a model: the mean of its chunks' live vectors (cosine ignores the
# length, so the mean needs no normalizing). The same statement after a load, an upgrade and a
# switch, so every item vector is computed one way. Items with no chunks get none.
# {items}: these items (a load, a prune) or every item with chunks (an upgrade, a switch), as above.
_ITEM_VECTORS = """
INSERT INTO item_vectors (item_id, model, day, embedding)
SELECT c.item_id, %(model)s, i.day, avg(c.embedding)
FROM chunks c JOIN items i USING (item_id) {items}
GROUP BY c.item_id, i.day
ON CONFLICT (item_id, model) DO UPDATE SET embedding = excluded.embedding
"""
ITEM_VECTORS = _ITEM_VECTORS.format(items="WHERE c.item_id = ANY(%(items)s)")
ALL_ITEM_VECTORS = _ITEM_VECTORS.format(items="")


def save_item_vectors(conn, model: str, item_ids: list[str] | None = None) -> None:
    """The item vectors of these items (None: every item with chunks) for the live vectors,
    which come from `model`."""
    if item_ids is None:
        conn.execute(ALL_ITEM_VECTORS, {"model": model})
    else:
        conn.execute(ITEM_VECTORS, {"model": model, "items": item_ids})


def prefix(chunk: Chunk) -> str | None:
    """What the chunk's embedded text holds before its text (Chunk: "<title> > <section path>"
    and a line break), stored instead of a second copy of the text; None if it is the text
    alone. A chunk whose embedded text has another form is refused (ValueError)."""
    if chunk.text_for_embedding == chunk.text:
        return None
    if not chunk.text_for_embedding.endswith("\n" + chunk.text):
        raise ValueError(f"{chunk.chunk_id}: text_for_embedding is not <prefix>\\n<text>")
    return chunk.text_for_embedding.removesuffix("\n" + chunk.text)


# How long the schema step and the upgrade wait for a lock before giving up (the run then fails,
# and is run again): never more than this behind a load or a search, nor in front of the searches
# that queue behind them.
LOCK_TIMEOUT = "5s"
CHUNKS_EXIST = "SELECT to_regclass('chunks') IS NOT NULL"


def prepare(conn, check=None) -> None:
    """The tables, brought up to date, before any mode reads or writes them. Both steps lock chunks
    before items, as loads and searches do, so none of them can deadlock with another: the schema
    step locks chunks first (its CREATE INDEX IF NOT EXISTS locks items even when the index exists),
    and is committed before the upgrade. check(conn), if given, runs before the upgrade, in its
    transaction."""
    conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
    if conn.execute(CHUNKS_EXIST).fetchone()[0]:  # none in a new database
        conn.execute("LOCK TABLE chunks IN SHARE MODE")
    conn.execute(SCHEMA)
    conn.commit()
    conn.execute(f"SET LOCAL lock_timeout = '{LOCK_TIMEOUT}'")
    if check:
        check(conn)
    upgrade(conn)
    conn.commit()


# The items of older editions that still have chunks other than their vote passage: --prune
# deletes those chunks. An item already pruned keeps its vote passage and isn't picked again.
OLD_ITEMS = """
SELECT DISTINCT item_id FROM chunks JOIN items USING (item_id)
WHERE day < (SELECT day FROM passages_since) AND NOT vote_passage
"""
PRUNE = """
DELETE FROM chunks c USING items i
WHERE c.item_id = ANY(%s) AND NOT c.vote_passage
  AND i.item_id = c.item_id AND i.day < (SELECT day FROM passages_since)
"""
# The items of the editions that keep all their chunks (passages_since): every item while fewer
# than KEEP_EDITIONS have papers.
WINDOW_ITEMS = """
SELECT item_id FROM items WHERE day >= coalesce((SELECT day FROM passages_since), '-infinity')
"""


def prune() -> int:
    """--prune: delete the chunks of the items older than the newest KEEP_EDITIONS editions with
    papers (passages_since), all but each item's vote passage. Nothing while fewer have papers.
    Everything else stays: the items, their item vectors, vote passages, figures and posts, and the
    bucket's files, so an older item keeps its page, its related items and its weight in readers'
    votes, and its day can be loaded again. Returns how many chunks were deleted."""
    run = Run("index", params={"mode": "prune", "keep_editions": KEEP_EDITIONS})
    deleted = 0
    with connect() as conn:
        prepare(conn)  # an older database first gets its item vectors and vote passages
        # A day loaded by mistake after today would make the window skip editions still in use.
        query = "SELECT max(day) FROM items"
        if (newest := conn.execute(query).fetchone()[0]) and newest > datetime.now(EASTERN).date():
            raise SystemExit(f"items of {newest}, after today (Eastern): nothing deleted")
        since = conn.execute("SELECT day FROM passages_since").fetchone()[0]
        run.params["oldest_kept"] = since and since.isoformat()
        with conn.transaction():
            items = [i for (i,) in conn.execute(OLD_ITEMS)]
            # From all their chunks, before they go: no item loses its vector, and none is ever
            # computed again from its vote passage alone.
            save_item_vectors(conn, column_model(conn, "embedding"), items)
            # The day checked again: an item loaded again under a newer day since keeps its chunks.
            deleted = conn.execute(PRUNE, (items,)).rowcount
        conn.commit()
        # The space the deleted rows took goes to the next load, and the planner's statistics
        # follow the smaller table (VACUUM runs outside a transaction). No index to rebuild.
        conn.autocommit = True
        conn.execute("VACUUM (ANALYZE) chunks")
    log.info("deleted %d chunks of the editions before %s (newest %d with papers kept)",
             deleted, since or "none", KEEP_EDITIONS)  # fmt: skip
    run.outputs.append({"table": "chunks", "deleted": deleted})
    log.info("wrote %s", run.save())
    return deleted


def upgrade_only() -> None:
    """--upgrade: the layout brought up to date, and nothing else: no embedding, no GPU."""
    with connect() as conn:
        prepare(conn)
        conn.commit()


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, password=Path(PASSWORD_FILE).read_text().strip())


def read_source(source: str, day: date, run: Run) -> tuple[list[Item], list[Chunk], list[Figure]]:
    """One source's items of the day with their own page, and their chunks and figures. Posts
    are left out (load_posts loads them). Raises ValueError for a file that is missing or doesn't
    fit: the source's old rows then stay."""
    items_file = paths.items_file(source, day)
    if not items_file.exists():  # a paper source's, even empty: papers are the app's main path
        raise ValueError(f"{items_file} is missing")
    run.add_input(items_file)
    items = [item for item in read_jsonl(items_file, Item) if item.kind in STANDALONE_KINDS]
    # A re-run finds a source's old rows by its folder's name, and ids must not cross sources.
    if any(item.source != source or not item.item_id.startswith(f"{source}:") for item in items):
        raise ValueError(f"{items_file} holds items of another source than {source}")
    if not items and source not in PAPER_SOURCES:
        return [], [], []  # posts only, as Hacker News
    item_ids = {item.item_id for item in items}
    records = {}
    for name, file, model in [("chunks", paths.chunks_file(source, day), Chunk),
                              ("figures", paths.figures_file(source, day), Figure)]:  # fmt: skip
        # Written even empty: loading without it would empty the source's day of search.
        if not file.exists():
            old = file.parent.parent / file.name  # derived/chunks/<day>.jsonl, before sources
            if old.exists():
                raise ValueError(f"{file} is missing, and {old} is in the old layout: move it "
                                 f"under {source}/ (src/index/README.md)")  # fmt: skip
            raise ValueError(f"{file} is missing: the step that writes {source}'s {name} "
                             "(process_papers for arXiv) didn't write it")  # fmt: skip
        run.add_input(file)
        records[name] = read_jsonl(file, model)
        # Checked here rather than by the foreign key, so a broken file costs no embedding.
        missing = {r.item_id for r in records[name]} - item_ids
        if missing:
            raise ValueError(f"{file} has {name} of items not in {items_file}: {sorted(missing)}")
    # A chunk's id names its item, so a source can't replace another source's chunks.
    if any(not c.chunk_id.startswith(f"{c.item_id}#") for c in records["chunks"]):
        raise ValueError(f"{paths.chunks_file(source, day)} has chunk ids not <item_id>#…")
    for c in records["chunks"]:
        prefix(c)  # its embedded text can be rebuilt from its text (the re-embed does)
    return items, records["chunks"], records["figures"]


def embed_source(chunks: list[Chunk], run: Run) -> list:
    """One vector per chunk, from the embed service or on this machine's CPU. Slow, so done
    before the source's transaction opens."""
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
    if len(vectors) != len(chunks):
        raise ValueError(f"embedding returned {len(vectors)} vectors for {len(chunks)} chunks")
    return vectors


def texts_digest(chunks: list[Chunk]) -> str:
    """One checksum of the chunks' embedded texts, in order: the vectors file is reused only for
    the very texts it was computed from."""
    digest = hashlib.sha256()
    for chunk in chunks:
        digest.update(chunk.text_for_embedding.encode() + b"\0")
    return digest.hexdigest()


def saved_vectors(source: str, day: date, chunks: list[Chunk], run: Run) -> list | None:
    """The chunks' vectors from the source's vectors file, if it was written with this model for
    these texts; None otherwise."""
    file = paths.vectors_file(source, day)
    if not file.exists():
        return None
    try:
        with np.load(file) as saved:
            found = (str(saved["model"]), str(saved["texts"]))
            vectors = list(saved["vectors"].astype(np.float32))
    # Unreadable (cut short, or not ours): embedded again and written anew, never a failed source.
    except (OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile) as error:
        log.warning("%s: %s can't be read (%s): embedding again", source, file, error)
        return None
    if found != (LABEL, texts_digest(chunks)):
        log.info("%s: %s is for other texts or another model: embedding again", source, file)
        return None
    run.add_input(file)
    log.info("%s: %d vectors read from %s, nothing embedded", source, len(vectors), file)
    return vectors


def save_vectors(source: str, day: date, chunks: list[Chunk], vectors: list, run: Run) -> None:
    """The vectors, in half precision as in the database, with their model and texts' checksum.
    Written under another name, then renamed: a stopped write leaves no file that looks whole. A
    cache: a write that fails is logged, and the source loads all the same."""
    file = paths.vectors_file(source, day)
    part = file.with_name(file.name + ".part")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with part.open("wb") as f:
            np.savez(f, model=LABEL, texts=texts_digest(chunks),
                     vectors=np.array(vectors, dtype=np.float16))  # fmt: skip
        part.replace(file)
    except OSError as error:
        log.warning("%s: %s not written (%s): loading anyway", source, file, error)
        return
    run.add_output(file)


def load(conn: psycopg.Connection, source: str, day: date, items: list[Item],
         chunks: list[Chunk], vectors: list, figures: list[tuple], run_id: str) -> None:  # fmt: skip
    """Replace the source's items of the day, with their chunks, item vectors and figures. One
    transaction: readers see the old ones or the new ones, never half."""
    with conn.transaction(), conn.cursor() as cur:
        # The live model again, under a lock on chunks that --switch waits for (it renames the
        # columns under ACCESS EXCLUSIVE): a switch since the run's first check is seen here, and
        # none can come before the inserts. Explicit, since the DELETE below locks chunks only
        # when it deletes rows. ROW EXCLUSIVE, as the inserts take anyway: searches don't wait.
        cur.execute("LOCK TABLE chunks IN ROW EXCLUSIVE MODE")
        check_live_model(conn)
        # The source's day (re-runs), and any of these items loaded under another day. Their
        # chunks, item vectors and figures go with them (ON DELETE CASCADE).
        cur.execute("DELETE FROM items WHERE (day = %s AND source = %s) OR item_id = ANY(%s)",
                    (day, source, [i.item_id for i in items]))  # fmt: skip
        cur.executemany(
            "INSERT INTO items (item_id, day, source, kind, title, abstract, url, published_at,"
            " categories, details, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [item_row(i, day, run_id) for i in items],
        )
        cur.executemany(
            "INSERT INTO chunks (chunk_id, item_id, ord, section_path, text, prefix, embedding,"
            " run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            [(c.chunk_id, c.item_id, c.ord, c.section_path, c.text, prefix(c), v, run_id)
             for c, v in zip(chunks, vectors, strict=True)],
        )  # fmt: skip
        ids = [i.item_id for i in items]
        cur.execute(VOTE_PASSAGES, {"items": ids})
        save_item_vectors(cur, LABEL, ids)
        cur.executemany(
            "INSERT INTO figures (figure_id, item_id, number, caption, url, run_id)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            figures,
        )


# embed failing: unreachable, refusing our token, or serving another model. It would fail every
# source after it, so those with chunks to embed are not tried again.
EMBED_ERRORS = (RuntimeError, httpx.HTTPError, google.auth.exceptions.GoogleAuthError)


def run_day(day: date) -> list[str]:
    """Load the day's items of every source, one source at a time: read, embed, then replace its
    rows in one transaction. Returns the sources that couldn't be loaded."""
    sources = paths.item_sources(day)
    if not sources:  # even a day without papers has arXiv's (empty) file: this is a wrong RUMI_DAY
        raise ValueError(f"no source wrote items for {day}")
    sources = sorted(set(sources) | set(PAPER_SOURCES))  # a missing paper source fails
    run = Run("index", params={"day": day.isoformat(), "model": MODEL,
                               "model_revision": MODEL_REVISION, "dimensions": DIMENSIONS})  # fmt: skip
    loaded, failed, totals = {}, [], {"items": 0, "chunks": 0, "figures": 0}
    embed_down = False
    with connect() as conn:
        # The live model checked before any source, outside their try: another model stops all.
        prepare(conn, check_live_model)
        register_vector(conn)  # lets psycopg send numpy arrays as pgvector values
        # Ends the transaction those opened, keeping the live model's name on a first run: each
        # source's below is then its own, committed when it ends, not a savepoint of one
        # transaction kept open for the whole run.
        conn.commit()
        for source in sources:
            try:
                items, chunks, figures = read_source(source, day, run)
                figures = figure_rows(figures, run.run_id)
                log.info("%s: read %d items, %d chunks and %d figures with a URL for %s",
                         source, len(items), len(chunks), len(figures), day)  # fmt: skip
                vectors = saved_vectors(source, day, chunks, run) if chunks else []
                if vectors is None:  # chunks without saved vectors: embed them
                    if embed_down:
                        raise ValueError("embed failed earlier in this run")
                    vectors = embed_source(chunks, run)
                    save_vectors(source, day, chunks, vectors, run)
                load(conn, source, day, items, chunks, vectors, figures, run.run_id)
            # A --switch since the run's first check (load checks again): this source keeps its
            # old rows, and the ones after it fail the same way. Before EMBED_ERRORS, which
            # would take it for embed failing.
            except OtherLiveModel as error:
                log.error("%s not loaded: %s", source, error)
                failed.append(source)
                continue
            # The sources loaded before stay; a source with nothing to embed still loads.
            except EMBED_ERRORS as error:
                log.error("%s not loaded: embed failed: %s", source, error)
                failed.append(source)
                embed_down = True
                continue
            # A missing file, a record that doesn't fit its schema (pydantic's error is a
            # ValueError), a chunk or figure whose item is missing or whose id doesn't name it, a
            # vector per chunk missing, or rows the database refuses (the same chunk twice).
            # The source's old rows stay.
            except (ValueError, psycopg.Error) as error:
                log.error("%s not loaded: %s", source, error)
                failed.append(source)
                continue
            if items:
                loaded[source] = len(items)
            for table, rows in [("items", items), ("chunks", chunks), ("figures", figures)]:
                totals[table] += len(rows)

    run.params["items_by_source"], run.params["failed"] = loaded, failed
    # The outputs are database rows, not files: each row carries this run's run_id.
    for table, records in totals.items():
        run.outputs.append({"table": table, "records": records})
    log.info("loaded %d items, %d chunks and %d figures into Postgres",
             totals["items"], totals["chunks"], totals["figures"])  # fmt: skip
    log.info("wrote %s", run.save())
    return failed


# The chunks with no vector in chunk_vectors_next yet, after a chunk id (one pass, resumable), and
# their embedded text rebuilt: prefix, a line break, the text; the text alone if no prefix.
NEXT_BATCH = """
SELECT c.chunk_id, concat_ws(E'\\n', c.prefix, c.text) FROM chunks c
WHERE c.chunk_id > %s AND NOT EXISTS (SELECT FROM chunk_vectors_next n WHERE n.chunk_id = c.chunk_id)
ORDER BY c.chunk_id LIMIT %s
"""
# A batch's vectors, for the chunks still there: one deleted while the batch was embedded (the
# prune, a day loaded again) is skipped. FOR KEY SHARE waits for a delete in progress, then sees it.
INSERT_NEXT = f"""
INSERT INTO {NEXT} (chunk_id, embedding)
SELECT chunk_id, %s FROM chunks WHERE chunk_id = %s FOR KEY SHARE
ON CONFLICT DO NOTHING
"""
MISSING = """
SELECT count(*) FROM chunks c
WHERE NOT EXISTS (SELECT FROM chunk_vectors_next n WHERE n.chunk_id = c.chunk_id)
"""


def reembed() -> None:
    """Every stored chunk embedded again with MODEL, into chunk_vectors_next. Live searches keep
    using chunks.embedding meanwhile, and chunks' rows are never updated. Chunks are read from the
    database (no day files), 256 at a time, each batch committed: a stopped run resumes where it
    was, and chunks of days indexed meanwhile are picked up by running it again."""
    run = Run("index", params={"mode": "reembed", "model": MODEL,
                               "model_revision": MODEL_REVISION, "dimensions": DIMENSIONS})  # fmt: skip
    if EMBED_URL:
        client = httpx.Client(base_url=EMBED_URL, auth=add_token, timeout=600)
        health = check_embed(client)
        run.params["embedder"] = {"url": EMBED_URL, "device": health["device"],
                                  "gpu": health["gpu"], "code_version": health["git_commit"]}  # fmt: skip

        def vectors_for(texts: list[str]) -> list:
            body = {"texts": texts, "kind": "document"}
            return list(np.array(call(client, "POST", "/embed", json=body)["vectors"], np.float32))
    else:
        model = cpu_model()
        run.params["embedder"] = {"device": "cpu"}

        def vectors_for(texts: list[str]) -> list:
            return list(model.encode(texts, batch_size=BATCH_SIZE, normalize_embeddings=True))

    with connect() as conn:
        prepare(conn)
        if column_model(conn, "embedding", NEXT) != LABEL:  # empty, or another model's: start over
            conn.execute(f"TRUNCATE {NEXT}")
            name_column_model(conn, "embedding", LABEL, NEXT)
        # Item vectors of a third model (one before the live one): no table holds its chunk
        # vectors any more, so --switch can't go back to it.
        live = column_model(conn, "embedding")
        conn.execute("DELETE FROM item_vectors WHERE model <> ALL(%s)", ([live, LABEL],))
        conn.commit()
        register_vector(conn)
        (left,) = conn.execute(MISSING).fetchone()
        log.info("%d chunks to embed with %s", left, LABEL)
        done, after, start = 0, "", time.perf_counter()
        while rows := conn.execute(NEXT_BATCH, (after, REQUEST_SIZE)).fetchall():
            vectors = vectors_for([text for _, text in rows])
            with conn.cursor() as cur:
                cur.executemany(INSERT_NEXT, [(v, chunk_id) for v, (chunk_id, _) in
                                              zip(vectors, rows, strict=True)])  # fmt: skip
            conn.commit()
            done, after = done + len(rows), rows[-1][0]
            log.info("embedded %d/%d chunks", done, left)
    log.info("re-embedded %d chunks in %.0f s", done, time.perf_counter() - start)
    run.outputs.append({"table": NEXT, "records": done})
    log.info("wrote %s", run.save())


# Every chunk gets its re-embedded vector.
SWAP = """
UPDATE chunks c SET embedding = n.embedding FROM chunk_vectors_next n WHERE n.chunk_id = c.chunk_id
"""


def switch() -> None:
    """Put the re-embedded vectors live, and empty chunk_vectors_next: the old vectors would only
    serve going back until the next load (about 1 GB at 4 editions), so going back is re-embedding
    with the old model. One transaction: searches read the old vectors until it ends, then the new
    ones, never a mix. Its lock stops loads, not searches. In the same transaction, every item of
    the window gets its item vector for the new model. Then VACUUM: every chunk's row was written
    again, and the old copies' space goes to the next loads."""
    with connect() as conn:
        prepare(conn)
        live, new = column_model(conn, "embedding"), column_model(conn, "embedding", NEXT)
        if new is None:
            raise RuntimeError("no re-embedded vectors to switch to: run --reembed first")
        if live is None:
            raise RuntimeError(
                "the live vectors' model is unknown: index a day first, which names it"
            )
        conn.commit()  # ends the reads' transaction: the swap below is its own, and so is its lock
        start = time.perf_counter()
        with conn.transaction():
            # No day can be indexed between the count and the swap; searches go on.
            conn.execute("LOCK TABLE chunks IN SHARE MODE")
            if missing := conn.execute(MISSING).fetchone()[0]:
                raise RuntimeError(
                    f"{missing} chunks have no {new} vector yet: run --reembed again"
                )
            conn.execute(SWAP)
            conn.execute(f"TRUNCATE {NEXT}")
            name_column_model(conn, "embedding", new)
            conn.execute(f"COMMENT ON COLUMN {NEXT}.embedding IS NULL")  # empty: no model
            # Items whose chunks were pruned keep only the old model's vector: their mean can't be
            # computed again from the vote passage alone (README).
            save_item_vectors(conn, new, [i for (i,) in conn.execute(WINDOW_ITEMS)])
        log.info("live: %s (was %s: going back is --reembed with it, then --switch), in %.1f s",
                 new, live, time.perf_counter() - start)  # fmt: skip
        conn.autocommit = True
        conn.execute("VACUUM (ANALYZE) chunks")


def main(argv: list[str] | None = None) -> None:
    """The day in RUMI_DAY, or --reembed, --switch, --upgrade or --prune (docstring above). argv: the command line's
    flags (sys.argv[1:] when run); none if not given, as in the tests."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # not a line per request
    parser = argparse.ArgumentParser(description="Embed chunks into Postgres (docstring above)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--reembed", action="store_true", help="every chunk again, into chunk_vectors_next"
    )
    mode.add_argument("--switch", action="store_true", help="swap the live and the new vectors")
    mode.add_argument("--upgrade", action="store_true", help="only update an older layout")
    mode.add_argument("--prune", action="store_true", help="delete older editions' chunks")
    args = parser.parse_args(argv or [])
    if args.reembed:
        reembed()
    elif args.switch:
        switch()
    elif args.upgrade:
        upgrade_only()
    elif args.prune:
        prune()
    else:
        not_loaded = run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the day, from .env
        if not_loaded:
            sys.exit(f"not loaded: {', '.join(not_loaded)}")  # exit code 1: the run shows as failed


if __name__ == "__main__":
    main(sys.argv[1:])
