# index

Embeds each chunk of a day's papers with Qwen3-Embedding-0.6B and loads the papers and chunks into Postgres + pgvector, where the API searches them by meaning (vectors) and by keywords (full-text search).

## Inputs and outputs

| | Where | Format |
|---|---|---|
| Reads | `normalized/items/arxiv/<day>.jsonl` | `Item` records |
| Reads | `derived/chunks/<day>.jsonl` | `Chunk` records |
| Writes | Postgres tables `items` and `chunks` | one row per paper / per chunk, each with this run's `run_id` |
| Writes | `manifests/index/<run_id>.json` | run manifest (model and revision in `params`) |

Re-running a day replaces that day's rows in one transaction.

## Run

```bash
docker compose run --rm --build index   # in Docker (starts db if needed)
cd src/index && uv run pytest           # tests
# outside Docker, with db running (docker compose up -d db):
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 \
  DATABASE_URL=postgresql://rumi@localhost:5432/rumi \
  POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password uv run python main.py
```

The first run downloads the model (~1.2 GB) into the `models` volume; later runs reuse it.

## Configuration

| Variable | Meaning |
|---|---|
| `RUMI_DAY` | The day to process (`YYYY-MM-DD`), set in `.env` |
| `DATABASE_URL` | Postgres to load into, without the password; set in `docker-compose.yml` |
| `POSTGRES_PASSWORD_FILE` | File holding the database password (default `/secrets/postgres_password`, i.e. `../secrets/postgres_password` mounted read-only) |
| `EMBED_BATCH_SIZE` | Chunks embedded at once (default 16); lower it if memory runs out |

## Design choices

- **Qwen3-Embedding-0.6B, pinned revision, on CPU**: an open model small enough to run on a laptop CPU, so the same model can later run on users' machines and be fine-tuned by us; its 1024 dimensions fit pgvector's HNSW limit (2,000).
- **float32 on CPU**, not the bfloat16 the model is saved in: CPUs without bfloat16 support (Apple M1, many x86) fall back to a path that was ~500x slower in our tests (0.6 vs ~350 tokens/s on an M1).
- **Vectors are normalized**, so cosine distance is the search metric (`vector_cosine_ops`).
- **Documents are embedded without an instruction**; Qwen3 adds its instruction to queries only.
- **Postgres + pgvector, not Chroma**: one database for papers, chunks and later users, with vector and keyword search in one SQL query. Self-hosted Chroma can't rank by keywords, so hybrid search would need a second store kept in sync.
  - Vector index: HNSW. Keyword index: GIN on a `tsvector` that Postgres generates from `text`, not `text_for_embedding`: the `title > section` prefix goes to the vector side only, so keyword hits come from the chunk's own words.
- **Papers are loaded too**, so the API can show titles, authors and abstracts and filter by category without reading files.
- **Embedding happens before the database transaction**, so the tables are locked only for the inserts.
