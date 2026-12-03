# index

Embeds each chunk of a day's items with Qwen3-Embedding-0.6B (or the fine-tuned model `embed` serves) and loads the items and chunks into Postgres + pgvector, where the API searches them by meaning (vectors). The items are those with their own page (`STANDALONE_KINDS`): arXiv's papers today, a lab's announcements later. Posts about them are `load_posts`'s.

The embedding runs on our GPU service, [`embed`](../embed/README.md) on Cloud Run, when `EMBED_URL` is set (the default in Compose), and on this machine's CPU otherwise.

## Inputs and outputs

| | Where | Format |
|---|---|---|
| Reads | `normalized/items/<source>/<day>.jsonl` | `Item` records, for every source that wrote that day; arXiv's is required, even empty |
| Reads | `derived/chunks/<source>/<day>.jsonl` | `Chunk` records: required from every source with papers or announcements that day, empty if it has none |
| Reads | `derived/figures/<source>/<day>.jsonl` | `Figure` records: required likewise, empty if it has none |
| Writes | Postgres tables `items`, `chunks` and `figures` | one row per item / per chunk / per figure with a URL, each with this run's `run_id` |
| Writes | `manifests/index/<run_id>.json` | run manifest (model, revision, items per source and the sources that failed in `params`; dtype and where it embedded too, unless the day had no chunk to embed) |

A new source needs no change here: it writes its files, and `index` loads them. Each source is read, embedded, then loaded in its own transaction, which replaces that source's rows of the day and leaves other sources alone. A source whose files are missing or broken (a record that doesn't fit, a chunk whose item is missing or whose id doesn't start with its item's) or whose rows Postgres refuses keeps its old rows; the others load, then the run fails so it is noticed. If `embed` fails, the sources already loaded stay, those with chunks left to embed are reported as not loaded, and those with none still load.

```bash
# A day processed before chunks and figures were filed by source fails until its two files are moved:
mkdir -p data/derived/chunks/arxiv data/derived/figures/arxiv
mv data/derived/chunks/2026-10-09.jsonl data/derived/chunks/arxiv/
mv data/derived/figures/2026-10-09.jsonl data/derived/figures/arxiv/
```

Two more modes change the model of every stored vector (next section): `--reembed` reads `chunks` and writes `chunks.embedding_next`, and `--switch` swaps the two vector columns.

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

## Changing the model

Searches compare a profile's vector with chunk vectors, so both must come from the same model. When a fine-tuned model is promoted, every stored chunk is embedded again before anything switches:

1. **`--reembed`**, with `EMBED_URL` pointing at an `embed` that serves the new model (a Cloud Run revision with no traffic) and `EMBED_MODEL`/`EMBED_MODEL_REVISION` set to it. It reads `text_for_embedding` from `chunks` (no day files needed) and writes the new vectors to a second column, `embedding_next`. Live searches keep using `embedding` meanwhile.
   - 256 chunks at a time, each batch committed: a stopped run resumes where it was. Run it again to pick up days indexed meanwhile.
   - If `embedding_next` holds another model's vectors (an earlier attempt, or the previous model after a switch), it is cleared first.
2. **`--switch`**, at the same time as `embed`'s traffic and the API's `EMBED_MODEL` move ([`embed`'s README](../embed/README.md#serve-a-fine-tuned-model)). It swaps `embedding` and `embedding_next` in one transaction, then rebuilds the HNSW index on the new live column. It refuses if any chunk has no new vector yet.
3. **Going back:** `--switch` again. The old vectors stay in `embedding_next` until the next `--reembed`. This works only until the next daily load: the passages it loads have no vector of the previous model, so `--switch` then refuses until `--reembed` has run again with the previous model.

```bash
EMBED_URL=https://next---embed-924630456969.us-east4.run.app \
  EMBED_MODEL=... EMBED_MODEL_REVISION=... uv run python main.py --reembed   # plus the Run settings above
uv run python main.py --switch
```

Each vector column names its model in a Postgres comment (`model@revision`, as the API's `EMBED_MODEL`), which stays with the column when it is renamed. A day is indexed only if `embedding`'s model is the one `index` is set to (checked before any source loads, then again in each source's transaction, which a `--switch` waits for), so a day can't add base vectors to a fine-tuned corpus. The first day indexed names it. The daily `index` job takes its model from the repository variables `EMBED_MODEL` and `EMBED_MODEL_REVISION` ([`src/daily_run/jobs.py`](../daily_run/jobs.py)), not from `.env`.

Profiles need nothing: their stored vectors carry their model and are recomputed when the API's model changes.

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
- **Items are loaded too**, so the API can show titles, authors and abstracts and filter by category without reading files. Paper fields (`categories`) come from `PaperDetails` only: an announcement has none (`{}`).
- **One transaction per source**, as in `load_posts`: a re-run of arXiv's day must not delete another source's day, and a broken source must not keep the others out. A source's files are checked before its chunks are embedded, so a broken file costs no GPU time. A missing chunks or figures file is an error, not an empty one: loading would empty that source's day of search. `embed` failing isn't retried for the sources after it, since it would fail them too; each source is loaded as soon as it is embedded, in a transaction committed when it ends, so the ones before keep their new rows and the API can read them meanwhile.
- **Figures with a URL only**: the paper page shows images by their address, so a figure that has only a file (drawn inside the HTML, or cropped from a PDF) waits until it has one. On 2026-11-16, 2,673 of 3,028 figures had an arXiv URL, covering 385 of the 442 papers. A figure's `number` is stored so the API can show a paper's first figures in order (Figure 10 after Figure 3).
- **Embedding happens before the database transaction**, so the tables are locked only for the inserts.
- **A second column for a new model, not a second table or database**: the re-embed needs no day files and leaves live searches alone, and the switch is a rename, so searches never see vectors from two models. Only one HNSW index at a time: two would double the index's share of the database's ~0.6 GB of memory. Between the swap and the end of the rebuild, searches compare every chunk of the day exactly, which Postgres does at one day's size anyway.
- **The model's name on the column, not on every row**: a column holds one model's vectors, and a comment moves with the column when it is renamed.

## Tests

- **Unit tests** (`tests/unit/`), with no network, database or model download: a fake connection stands in for Postgres, a fake model for Qwen3-Embedding, `httpx.MockTransport` for the `embed` service, and fakes for Google's login.
- **Tests on a real Postgres** (`tests/integration/`): the made-up day of `tests/day.py` loaded source by source, and changing the model. CI starts a throwaway database; locally they are skipped unless `TEST_DATABASE_URL` is set (the command is at the top of each file). Each test creates its own schema and drops it.

`uv run pytest --cov` reports **99%** of `main.py` with the database, as in CI (80% without).

- **Tested:**
  - the rows: a paper's categories and details (`{}` when it has none); only figures with a URL, with their number;
  - calling `embed`: at most 256 chunks per request, in order; retried when Cloud Run is briefly unavailable or unreachable, and stopped after 3 failures; a fresh token on every request, from a teammate's own login or from a service account (for `embed`'s address); refusing an `embed` that serves another model; the model read from `EMBED_MODEL`;
  - embedding on the CPU: the pinned model in float32, 512 tokens at most, unit vectors, documents without an instruction;
  - `run_day` end to end: the schema first, then the live model's check, then each source's lock on `chunks`, second check, `DELETE` and the inserts of its items, chunks (each with its vector) and figures in its own transaction, every row with the run's id, and the manifest's inputs, outputs and embedder (CPU, or the `embed` service's GPU and code version);
  - any source: arXiv's papers and a made-up lab's announcement (no details, chunks, an empty figures file) load side by side, each embedded on its own; posts are left out; a re-run replaces one source's day only; a missing chunks, figures or arXiv items file, a bad record, a chunk or figure whose item is missing or whose id names another item, an item filed under another source, a vector missing or rows Postgres refuses fail that source only, which keeps its old rows; `embed` failing keeps the sources already loaded; the exit code;
  - the `--reembed` and `--switch` flags, which run instead of the day;
  - refusing a day when the live vectors come from another model;
  - on Postgres: the first day names the live model; `--reembed` fills `embedding_next` and leaves `embedding` alone, through `embed` or on CPU, and records which in its manifest; a stopped re-embed resumes with only the missing chunks; another model's `embedding_next` is cleared first; `--switch` swaps the vectors and their model names, rebuilds the HNSW index, and makes a day indexed with the old model fail; `--switch` again goes back; `--switch` refuses before `--reembed`, or while chunks lack a new vector, and changes nothing; a `--switch` while a source is being embedded fails that source, which keeps its old rows, and leaves no vector of the old model under the new one's name; a `--switch` waits while a source is being loaded.
- **Also not tested:** the `if __name__ == "__main__":` line, which passes the command line's flags to `main()`.
