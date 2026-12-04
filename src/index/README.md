# index

Embeds each chunk of a day's items with Qwen3-Embedding-0.6B (or the fine-tuned model `embed` serves) and loads the items, their chunks and one vector per item into Postgres + pgvector, where the API searches them by meaning (vectors). The items are those with their own page (`STANDALONE_KINDS`): arXiv's papers today, a lab's announcements later. Posts about them are `load_posts`'s.

The embedding runs on our GPU service, [`embed`](../embed/README.md) on Cloud Run, when `EMBED_URL` is set (the default in Compose), and on this machine's CPU otherwise.

## Inputs and outputs

| | Where | Format |
|---|---|---|
| Reads | `normalized/items/<source>/<day>.jsonl` | `Item` records, for every source that wrote that day; arXiv's is required, even empty |
| Reads | `derived/chunks/<source>/<day>.jsonl` | `Chunk` records: required from every source with papers or announcements that day, empty if it has none |
| Reads | `derived/figures/<source>/<day>.jsonl` | `Figure` records: required likewise, empty if it has none |
| Writes | Postgres tables `items`, `chunks`, `item_vectors` and `figures` | one row per item / per chunk / per item and model / per figure with a URL; items, chunks and figures carry this run's `run_id` |
| Writes | `derived/vectors/<source>/<day>.npz` | each source's chunk vectors in half precision, with the model's name and a checksum of the texts embedded |
| Writes | `manifests/index/<run_id>.json` | run manifest (model, revision, items per source and the sources that failed in `params`; dtype and where it embedded too, unless the day had no chunk to embed) |

A new source needs no change here: it writes its files, and `index` loads them. Each source is read, embedded, then loaded in its own transaction, which replaces that source's rows of the day and leaves other sources alone. A source whose files are missing or broken (a record that doesn't fit, a chunk whose item is missing or whose id doesn't start with its item's) or whose rows Postgres refuses keeps its old rows; the others load, then the run fails so it is noticed. If `embed` fails, the sources already loaded stay, those with chunks left to embed are reported as not loaded, and those with none still load.

```bash
# A day processed before chunks and figures were filed by source fails until its two files are moved:
mkdir -p data/derived/chunks/arxiv data/derived/figures/arxiv
mv data/derived/chunks/2026-10-09.jsonl data/derived/chunks/arxiv/
mv data/derived/figures/2026-10-09.jsonl data/derived/figures/arxiv/
```

Two more modes change the model of every stored vector (next section): `--reembed` reads `chunks` and writes a side table, `chunk_vectors_next`, and `--switch` puts them live.

Every mode first brings an older database to the current layout ([below](#the-layout)); `--upgrade` does only that.

**Loading a day again needs no GPU:** each source's vectors are saved in the bucket (`derived/vectors/`, about 92 MB an edition) and read back instead of calling `embed` when the file names the same model and the same embedded texts (a checksum). A source with saved vectors also loads while `embed` is down.

**`--prune`** (the daily run, after `index`) deletes the chunks of the items older than the newest 4 editions with papers (`passages_since`), all but each item's vote passage, then runs `VACUUM (ANALYZE)`. Items, item vectors, vote passages, figures and the bucket stay ([`daily_run`](../daily_run/README.md#four-editions-of-passages-in-the-database)). Before deleting, it computes the item vectors of the items losing their chunks from all of them, so none is lost, and none is ever computed again from a vote passage alone. It refuses while an item is dated after today.

**Who reads `chunks`, inside the 4 editions and outside** (with lane G's front page):

| Reader | Inside | Outside (older items) |
|---|---|---|
| Votes (`accounts.VOTE_MEANS`) | the item's vote passage | the same: kept for good |
| `/search` and the front page's relevant items (`search.SQL`, one day) | every passage of that day | `/search` with such a day answers 404; the front page never asks |
| The front page's older hot items, votes' reorder (lane G's `BEST_PASSAGE_SQL`, `VOTED_SQL`) | the listed items' passages | not asked: their lists are the window's items |
| The item page's reasons (`search_client.CLOSEST_SQL`) | the closest passage | none: no reasons |
| Related items (`paper.py`) | `item_vectors`, no chunks | the same; after a model switch an older item has no vector of the new model, so it has no related items and isn't related to others |
| Topics (`home.TAG_AREA_SQL`, `TAG_LAB_SQL`, one day or load) | the day's passages | never compared again; topics already found stay |
| The chat (`chat.paper_text`) | the full text | "abstract only": the vote passage is not the paper |
| Context search (`context_search.CHUNKS_SQL`) | a paper of the newest day's catalog | not offered: the catalog is the newest day |
| The weekly email's preview (`build_digest`) | the front page | the front page's: the newest edition on `main`, 4 editions with lane G; days 5 to 7 of a week are not in it (the email lane's to decide) |
| `compare_retrieval.py` | its own scratch tables | not affected |
| `index --reembed` | every chunk | vote passages too: votes follow a model change |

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

1. **`--reembed`**, with `EMBED_URL` pointing at an `embed` that serves the new model (a Cloud Run revision with no traffic) and `EMBED_MODEL`/`EMBED_MODEL_REVISION` set to it. It rebuilds each chunk's embedded text from `chunks` (its `prefix`, a line break, its `text`; no day files needed) and writes the new vectors to a side table, `chunk_vectors_next` (a chunk's row goes with it). `chunks` is never written, so live searches go on as before.
   - 256 chunks at a time, each batch committed: a stopped run resumes where it was. Run it again to pick up days indexed meanwhile.
   - If the side table holds another model's vectors (an earlier attempt, or the previous model after a switch), it is emptied first, and item vectors of any model other than these two are deleted.
2. **`--switch`**, at the same time as `embed`'s traffic and the API's `EMBED_MODEL` move ([`embed`'s README](../embed/README.md#serve-a-fine-tuned-model)). In one transaction it gives every chunk its new vector, names the new model, empties the side table, and computes the window's items' vectors for the new model. Searches read the old vectors until it commits, then the new ones, never a mix; its lock stops loads, not searches. Then `VACUUM`. It refuses if any chunk has no new vector yet. An item whose chunks have been deleted keeps only its old model's vector.
3. **Going back is re-embedding:** `--reembed` with the previous model, then `--switch`. The old vectors are not kept: they would serve only until the next daily load (whose passages have none of them), at the cost of a copy of every vector (about 1 GB at 4 editions).

Measured inside 600 MB and 1 CPU at 4 editions (183,731 chunks, a stand-in model returning random vectors, so the database's part only): `--reembed` wrote for 23 s and left `chunks` at 947 MB; `--switch` took 36.6 s with its `VACUUM`, after which `chunks` takes 1,350 MB on disk (the old copies' space goes to the next loads); the side table, holding the old vectors in that measurement, took 1,014 MB, and is now emptied by the switch. Searches ran at 26 ms warm after it. A second column renamed by the switch, as before, had left `chunks` at 1,906 MB and searches at 119 ms, since every row then carried both vectors.

```bash
EMBED_URL=https://next---embed-924630456969.us-east4.run.app \
  EMBED_MODEL=... EMBED_MODEL_REVISION=... uv run python main.py --reembed   # plus the Run settings above
uv run python main.py --switch
```

`chunks.embedding` and `chunk_vectors_next.embedding` each name their model in a Postgres comment (`model@revision`, as the API's `EMBED_MODEL`); the switch names the new model on `chunks` and leaves the emptied side table unnamed. A day is indexed only if `embedding`'s model is the one `index` is set to (checked before any source loads, then again in each source's transaction, which a `--switch` waits for), so a day can't add base vectors to a fine-tuned corpus. The first day indexed names it. The daily `index` job takes its model from the repository variables `EMBED_MODEL` and `EMBED_MODEL_REVISION` ([`src/daily_run/jobs.py`](../daily_run/jobs.py)), not from `.env`.

Profiles need nothing: their stored vectors carry their model and are recomputed when the API's model changes.

## The layout

Sized for 4 editions of chunks on Cloud SQL's smallest machine (0.6 GB of memory):

- **One vector per item** (`item_vectors`): the mean of its chunks' vectors, written in the same transaction as the chunks, with the model's name on each row, and kept when the chunks are deleted (`--reembed` deletes only those of a model no column holds any more). **It serves related items only** (`src/api/paper.py`: 1.7 s to 2.5 ms at 4 editions); a search that ranked items on it first lost papers the front page picks unless it kept half to nine tenths of a day, so measure before ranking anything on it. Mean rather than the abstract chunk's vector: the items it ranks first hold more of exact search's results (on the example day, the 40 closest hold 99% of the top 10 chunks against 93%, for 60 profiles).
- **Chunk vectors in half precision** (`halfvec`), kept in the row (`STORAGE PLAIN`, set by `ALTER` so any Postgres version takes it): half the size; exact search found the same top 10 chunks as full precision (recall@10 1.00 over 30 made-up profiles, at 1 and 2 editions).
- **No vector index:** HNSW was half the table, did not fit in memory, and made loading slow. A search compares one day's chunks exactly (`src/api/search.py`).
- **Each item's vote passage** (`chunks.vote_passage`): its Abstract chunk, else its first, the vector a reader's 👍/👎 on it adds to their profile (the API's `VOTE_MEANS`). Marked once, at load or upgrade, by one SQL statement (`VOTE_PASSAGES`): the API reads the flag, and the deletion of older chunks (`--prune`) keeps it. A vote on a paper of any age therefore counts as it always did, and a model change re-embeds the passage like any other.
- **Which editions keep all their chunks** is one view, `passages_since`: the oldest of the newest 4 editions with papers (`KEEP_EDITIONS`), NULL while fewer have papers. The API reads it to tell an item whose passages are gone by its edition's age, not by whether a chunk row exists.
- **The embedded text is not stored twice:** `prefix` holds what came before the text (`<title> > <section path>`), and the re-embed rebuilds `prefix + "\n" + text`. A chunk whose embedded text has another form is refused before it is embedded.

Measured inside 600 MB (pgvector 0.8.5, Postgres 17, a laptop SSD) at 1 CPU and at 0.2 CPU (the small machine's shared core), with made-up editions built from the example day's vectors:

| | Before | After |
|---|---|---|
| One edition in `chunks` | 668 MB | 187 MB |
| Loading 52,566 chunks after the example day (`load()`), 1 CPU | 95 s | 5.7 s |
| Same, 0.2 CPU | 727 s | 56 s |

**Upgrading an older database** happens on the first run of any mode (`--upgrade` alone needs no `embed`), in one transaction, after the schema step's own (so it locks `chunks` before `items`, as loads and searches do, and can't deadlock with them); each waits at most 5 s for a lock (`LOCK_TIMEOUT`), then the run fails and changes nothing. The HNSW index is dropped, `text_for_embedding` is split into `prefix` (every row must split, or nothing changes), the vectors become half precision (a re-embed of the old layout, in `chunks.embedding_next`, is dropped: run `--reembed` again), each item's vote passage is marked, and every item with chunks gets its vector. A second run only reads the catalog. Searches wait while it runs, and fail past the API's 10 s limit. Example day alone (9,749 chunks): 0.5 s at 1 CPU, 4.0 s at 0.2 CPU, no search failed. With one edition more (54,749 chunks): 3.9 s and 22.7 s, when 2 of 11 searches failed; so it runs before the first edition is loaded. With 2 editions (99,749): 7.3 s at 1 CPU, and `chunks` went from 1,482 MB to 417 MB. Today's API queries run unchanged on the new layout, through pgvector's implicit cast from `vector` to `halfvec`.

- **Pause the daily job first** (no `index` running): an upgrade behind a load gives up after 5 s, searches queuing behind it wait up to that long.
- **Never kill it midway:** killing the database's backend rolls everything back but can leave the half-written table's files behind (325 MB in a test), which Cloud SQL can't clean; killing only the client keeps the lock until the `ALTER` ends.
- **Before running it,** check the passage count (about 0.08 ms each at 1 CPU: beyond about 110,000, searches would reach the API's 10 s limit) and the free disk (about half the size of `chunks`, and as much again for the write-ahead log).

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
- **Vectors are normalized**, so cosine distance (`<=>`) is the search metric. Item vectors are means, not unit length (norms 0.71 to 0.92 on the example day): they are compared with `<=>` only, never by dot product.
- **Documents are embedded without an instruction**; Qwen3 adds its instruction to queries only.
- **Postgres + pgvector, not Chroma**: one database for papers, chunks and later users, with vector and keyword search in one SQL query. Self-hosted Chroma can't rank by keywords, so hybrid search would need a second store kept in sync.
  - No vector index ([The layout](#the-layout)). Keyword index: GIN on a `tsvector` that Postgres generates from `text`, without the `title > section` prefix, which goes to the vector side only, so keyword hits come from the chunk's own words. `/search` is vector only; the home page matches labs with it (`src/api/home.py`).
  - An index on `items(day)`, since every search filters on one day. `details` is never NULL (`{}` when a paper has none).
- **Items are loaded too**, so the API can show titles, authors and abstracts and filter by category without reading files. Paper fields (`categories`) come from `PaperDetails` only: an announcement has none (`{}`).
- **One transaction per source**, as in `load_posts`: a re-run of arXiv's day must not delete another source's day, and a broken source must not keep the others out. A source's files are checked before its chunks are embedded, so a broken file costs no GPU time. A missing chunks or figures file is an error, not an empty one: loading would empty that source's day of search. `embed` failing isn't retried for the sources after it, since it would fail them too; each source is loaded as soon as it is embedded, in a transaction committed when it ends, so the ones before keep their new rows and the API can read them meanwhile.
- **Figures with a URL only**: the paper page shows images by their address, so a figure that has only a file (drawn inside the HTML, or cropped from a PDF) waits until it has one. On 2026-11-16, 2,673 of 3,028 figures had an arXiv URL, covering 385 of the 442 papers. A figure's `number` is stored so the API can show a paper's first figures in order (Figure 10 after Figure 3).
- **Embedding happens before the database transaction**, so the tables are locked only for the inserts.
- **A side table for a new model, not a second column or database**: the re-embed needs no day files, leaves live searches alone and writes no row of `chunks`, and the switch is one transaction, so searches never see vectors from two models. The item vectors are recomputed in the switch's transaction for the same reason.
- **The model's name on the column, not on every row**: a column holds one model's vectors, and a comment moves with the column when it is renamed. Item vectors carry it on each row instead: an item whose chunks are gone keeps its old model's vector, and `--switch` back makes it count again.

## Tests

- **Unit tests** (`tests/unit/`), with no network, database or model download: a fake connection stands in for Postgres, a fake model for Qwen3-Embedding, `httpx.MockTransport` for the `embed` service, and fakes for Google's login.
- **Tests on a real Postgres** (`tests/integration/`): the made-up day of `tests/day.py` loaded source by source, changing the model, and upgrading a database in the old layout. CI starts a throwaway database; locally they are skipped unless `TEST_DATABASE_URL` is set (the command is at the top of each file). Each test creates its own schema and drops it.

`uv run pytest --cov` reports **99%** of `main.py` with the database, as in CI (77% without).

- **Tested:**
  - the rows: each item's vote passage (its Abstract chunk, though a later one, else its first); `passages_since` (NULL with fewer than 4 editions with papers, an edition without papers not counted); a paper's categories and details (`{}` when it has none); only figures with a URL, with their number; a chunk's prefix (none when its text alone was embedded), and a chunk whose embedded text is neither refused before it is embedded;
  - calling `embed`: at most 256 chunks per request, in order; retried when Cloud Run is briefly unavailable or unreachable, and stopped after 3 failures; a fresh token on every request, from a teammate's own login or from a service account (for `embed`'s address); refusing an `embed` that serves another model; the model read from `EMBED_MODEL`;
  - embedding on the CPU: the pinned model in float32, 512 tokens at most, unit vectors, documents without an instruction;
  - `run_day` end to end: the schema first, then the live model's check, then the look for an older layout, then each source's lock on `chunks`, second check, `DELETE` and the inserts of its items, chunks (each with its vector), item vectors and figures in its own transaction, every row with the run's id, and the manifest's inputs, outputs and embedder (CPU, or the `embed` service's GPU and code version);
  - any source: arXiv's papers and a made-up lab's announcement (no details, chunks, an empty figures file) load side by side, each embedded on its own; posts are left out; a re-run replaces one source's day only; a missing chunks, figures or arXiv items file, a bad record, a chunk or figure whose item is missing or whose id names another item, an item filed under another source, a vector missing or rows Postgres refuses fail that source only, which keeps its old rows; `embed` failing keeps the sources already loaded; the exit code;
  - the `--reembed`, `--switch`, `--upgrade` and `--prune` flags, which run instead of the day;
  - the vectors file: written in half precision with the model and the texts' checksum; read back instead of embedding when both match, embedded again when either differs; a source with saved vectors loads while `embed` is down; listed in the manifest; an unreadable file is embedded again and written anew;
  - `--prune` refuses while an item is dated after today;
  - refusing a day when the live vectors come from another model;
  - on Postgres: the first day names the live model and writes one item vector per item with chunks, as half precision with no vector index; `--reembed` fills `chunk_vectors_next` from the rebuilt embedded text and writes no row of `chunks`, through `embed` or on CPU, and records which in its manifest; a stopped re-embed resumes with only the missing chunks; another model's side table is emptied first; `--switch` puts the new vectors live, names their model, empties the side table, computes the new model's item vectors, keeps the old ones, and makes a day indexed with the old model fail; `--switch` again refuses, and going back is `--reembed` with the old model then `--switch`; an item whose chunks were deleted before the switch keeps only its old vector; `--reembed` deletes item vectors of a third model; `--switch` refuses before `--reembed`, or while chunks lack a new vector, and changes nothing; a `--switch` while a source is being embedded fails that source, which keeps its old rows, and leaves no vector of the old model under the new one's name; a `--switch` waits while a source is being loaded;
  - upgrading the old layout: every chunk kept, its vector the same to half precision and its embedded text rebuildable, no HNSW index, the column's model name kept (or the base model's if it had none), item vectors as the mean of each item's chunks, vote passages marked, an older `embedding_next` dropped, vectors kept in the row (a new table's too); a second upgrade rewrites nothing; one chunk whose embedded text can't be split stops it and changes nothing; the daily load upgrades first;
  - `--prune`: only the newest 4 editions with papers keep all their chunks (an edition without papers neither counts nor loses any); older items keep their vote passage (an Abstract chunk, else the first), their rows and their item vectors, never computed again; nothing deleted while fewer than 4 editions have papers; a second prune deletes nothing; an item without its vector gets it before its chunks go; an item loaded again under a newer day while the prune runs keeps its chunks; a reader's up and down votes on a paper and an announcement give the same vectors (the API's own `VOTE_MEANS`, read from `src/api/accounts.py`) six editions later, and after `--reembed` and `--switch`, when the new model's item vectors go to the window's items only.
- **Also not tested:** the `if __name__ == "__main__":` line, which passes the command line's flags to `main()`.
