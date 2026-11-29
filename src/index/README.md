# index

Embeds each chunk of a day's papers with Qwen3-Embedding-0.6B (or the fine-tuned model `embed` serves) and loads the papers and chunks into Postgres + pgvector, where the API searches them by meaning (vectors).

The embedding runs on our GPU service, [`embed`](../embed/README.md) on Cloud Run, when `EMBED_URL` is set (the default in Compose), and on this machine's CPU otherwise.

## Inputs and outputs

| | Where | Format |
|---|---|---|
| Reads | `normalized/items/arxiv/<day>.jsonl` | `Item` records |
| Reads | `derived/chunks/<day>.jsonl` | `Chunk` records |
| Reads | `derived/figures/<day>.jsonl` | `Figure` records |
| Writes | Postgres tables `items`, `chunks` and `figures` | one row per paper / per chunk / per figure with a URL, each with this run's `run_id` |
| Writes | `manifests/index/<run_id>.json` | run manifest (model, revision, dtype, and where it ran in `params`) |

Re-running a day replaces that day's rows in one transaction.

## Run

```bash
docker compose run --rm --no-deps index   # in Docker, with db running and the images from the last make run
cd src/index && uv run pytest             # tests
# outside Docker, with db running (docker compose up -d db), using your own Google login:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 \
  DATABASE_URL=postgresql://rumi@localhost:5432/rumi \
  POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password \
  EMBED_URL=https://embed-924630456969.us-east4.run.app uv run python main.py
```

**Credentials for `embed`**, which accepts only callers with the Cloud Run Invoker role:
- In Docker: the key of the `embed-invoker` service account (Invoker role only), `../secrets/embed-invoker.json`, mounted read-only at `/secrets`.
- Outside Docker: your own Google login, after `gcloud auth application-default login` once.

On CPU (no `EMBED_URL`), the first run downloads the model (~1.2 GB) into the `models` volume; later runs reuse it.

Measured from a laptop on the whole of 2026-10-09 (112 papers, 10,197 chunks, 2.8M tokens): **4 min 43 s in all**, of which 41 s to wake the GPU service after it had scaled to zero, 206 s to embed (13,800 tokens/s) and 35 s to load into Postgres. After the chunking fixes (9,749 chunks, 2.67M tokens; [`docs/pipeline-run/`](../../docs/pipeline-run/)), 3 min 33 s in Docker: 15 s to start the GPU service, 190 s to embed (14,069 tokens/s), 8 s to load. On an M1 CPU, 1,438 of those chunks (386k tokens) took ~18 min, so the whole day would take about 2 h.

## Configuration

| Variable | Meaning |
|---|---|
| `RUMI_DAY` | The day to process (`YYYY-MM-DD`), set in `.env` |
| `DATABASE_URL` | Postgres to load into, without the password; set in `docker-compose.yml` |
| `POSTGRES_PASSWORD_FILE` | File holding the database password (default `/secrets/postgres_password`, i.e. `../secrets/postgres_password` mounted read-only) |
| `EMBED_URL` | The `embed` service; set in `docker-compose.yml`. Empty: embed on CPU |
| `GOOGLE_APPLICATION_CREDENTIALS` | The key used to call `embed` in Docker (`/secrets/embed-invoker.json`) |
| `EMBED_BATCH_SIZE` | On CPU: chunks embedded at once (default 16); lower it if memory runs out |
| `EMBED_MODEL`, `EMBED_MODEL_REVISION` | The model `embed` must serve (default: the base model at its pinned revision); set in `.env` when a fine-tuned model is promoted ([`embed`'s README](../embed/README.md#serve-a-fine-tuned-model)). The CPU path embeds with the base model only |

## Design choices

- **Qwen3-Embedding-0.6B, pinned revision**: an open model small enough to run on a laptop CPU, so the same model can later run on users' machines and be fine-tuned by us; its 1024 dimensions fit pgvector's HNSW limit (2,000).
- **On a GPU service, with CPU as the fallback**: a whole day (2.8M tokens) takes ~2 h on a laptop CPU and a few minutes on the L4. The CPU path stays so the pipeline runs without GCP access. `index` checks that the service runs the model and revision it is set to before using it.
- **A fresh token for every request to `embed`**: a token lasts an hour, and a slow day can take longer.
- **256 chunks per request**: the vectors come back as ~5 MB of JSON, well under Cloud Run's 32 MB limit. Requests that fail because Cloud Run is briefly unavailable are retried.
- **float32 on CPU**, not the bfloat16 the model is saved in: CPUs without bfloat16 support (Apple M1, many x86) fall back to a path that was ~500x slower in our tests (0.6 vs ~350 tokens/s on an M1). The GPU service uses bfloat16; its vectors match the CPU ones closely (cosine ≥ 0.998), but a day's chunks and the queries should go through the same path.
- **Vectors are normalized**, so cosine distance is the search metric (`vector_cosine_ops`).
- **Documents are embedded without an instruction**; Qwen3 adds its instruction to queries only.
- **Postgres + pgvector, not Chroma**: one database for papers, chunks and later users, with vector and keyword search in one SQL query. Self-hosted Chroma can't rank by keywords, so hybrid search would need a second store kept in sync.
  - Vector index: HNSW. Keyword index: GIN on a `tsvector` that Postgres generates from `text`, not `text_for_embedding`: the `title > section` prefix goes to the vector side only, so keyword hits come from the chunk's own words. `/search` is vector only; the home page matches labs with it (`src/api/home.py`).
  - An index on `items(day)`, since every search filters on one day. `details` is never NULL (`{}` when a paper has none).
- **Papers are loaded too**, so the API can show titles, authors and abstracts and filter by category without reading files.
- **Figures with a URL only**: the paper page shows images by their address, so a figure that has only a file (drawn inside the HTML, or cropped from a PDF) waits until it has one. On 2026-11-16, 2,673 of 3,028 figures had an arXiv URL, covering 385 of the 442 papers. A figure's `number` is stored so the API can show a paper's first figures in order (Figure 10 after Figure 3).
- **Embedding happens before the database transaction**, so the tables are locked only for the inserts.

## Tests

Unit tests only (`tests/`), with no network, database or model download: a fake connection stands in for Postgres, a fake model for Qwen3-Embedding, `httpx.MockTransport` for the `embed` service, and fakes for Google's login. `uv run pytest --cov` reports **98%** of `main.py`.

- **Tested:**
  - the rows: a paper's categories and details (`{}` when it has none); only figures with a URL, with their number;
  - calling `embed`: at most 256 chunks per request, in order; retried when Cloud Run is briefly unavailable or unreachable, and stopped after 3 failures; a fresh token on every request, from a teammate's own login or from a service account (for `embed`'s address); refusing an `embed` that serves another model; the model read from `EMBED_MODEL`;
  - embedding on the CPU: the pinned model in float32, 512 tokens at most, unit vectors, documents without an instruction;
  - `run_day` end to end: the schema first, then the day's `DELETE` and the inserts of papers, chunks (each with its vector) and figures in one transaction, every row with the run's id, and the manifest's inputs, outputs and embedder (CPU, or the `embed` service's GPU and code version).
- **Not tested here: the SQL on a real Postgres** (the schema, `ON DELETE CASCADE`, the column types). The fake connection checks which statements run, with which values and in which order, not that Postgres accepts them. What checks it instead: every pipeline run (`make run`) loads a real day into Postgres.
- **Also not tested:** the `if __name__ == "__main__":` lines (logging setup, reading `RUMI_DAY`).
