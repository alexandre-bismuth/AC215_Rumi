# prepare_data

Builds the training-data snapshot for fine-tuning and evaluating the embedding model: Scholar Inbox ratings, split by user and by time, with an LLM-written profile per user. It is the first step of the training pipeline on Vertex AI (`src/pipeline/`), followed by train and evaluate.

**Status:** complete for a local run: loads, cleans and splits the ratings, fetches the papers' titles and abstracts from arXiv, has Gemini write each user's profile, and writes the snapshot. Not yet run on Vertex AI.

## Inputs and outputs

| | Path | Format |
|---|---|---|
| Reads | `gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv` (or `--ratings`) | Scholar Inbox ratings: `arxiv_id, user_id, rating, time` |
| Reads and adds to | `gs://rumi-ac215-ml/scholar_inbox/cache/metadata.jsonl` (or `--cache`) | arXiv titles and abstracts: `arxiv_id, title, abstract` (`null` when arXiv doesn't know the id) |
| Reads and adds to | `gs://rumi-ac215-ml/scholar_inbox/cache/profiles.jsonl` (or `--cache`) | Gemini profiles: `user_id, model, prompt_version, papers, profile_text, input_tokens, output_tokens` |
| Writes | `<out>/train.jsonl`, `val.jsonl`, `test.jsonl` | one row per (user, paper, rating): `profile_id, split, profile_text, item_id, title, abstract, label, rated_at` |
| Writes | `<out>/manifest.json` | source (dataset commit, file checksum), split parameters, counts from each step, profile model, prompt version, temperature and cost, code commit, each file's rows and SHA-256 |

## Run

```bash
cd src/prepare_data && uv run pytest   # tests
ARXIV_CONTACT_EMAIL=<you@example.org> uv run python main.py --ratings <your copy of rated_papers.csv> --cache <a local folder> --out <a local folder>   # outside Vertex
ARXIV_CONTACT_EMAIL=<...> uv run python main.py --ratings <...> --cache <...> --out <...> --sample 100   # 100 evaluation + 100 training users
```

On Vertex AI, the pipeline runs the image with `--out gs://rumi-ac215-ml/training-data/<snapshot>/`. There, without `ARXIV_CONTACT_EMAIL` or a Gemini key, the step reads the bucket's caches only (see "Calls only outside Vertex" below).

The raw data is CC BY-NC-ND 4.0: keep your copy outside the repo and never commit it ([source](https://github.com/avg-dev/scholar_inbox_datasets)).

## Versions (DVC)

Snapshots are versioned with DVC. Git holds only `training-data/<snapshot>.dvc`, a pointer with the folder's hash; the files are in `gs://rumi-ac215-ml/dvc_store/` (remote `gcs` in `.dvc/config`) and never in git (`training-data/.gitignore`). Versions are named by git tags `dataset_vNN`; `dataset_v01` holds both snapshots below.

| Snapshot | DVC hash | Size | Used by |
|---|---|---|---|
| `20261106-full` | `60f47583…` | 450 MB | the five runs comparing ways to weight users (11/07–11/08) |
| `20261106-200` | `cfa006e8…` | 23 MB | quick tests, the first GPU run |

To get a snapshot back, from the repo root (after `gcloud auth application-default login`, with read access to the bucket):

```bash
uvx --from 'dvc[gs]==3.67.1' dvc pull training-data/20261106-full.dvc   # or check out a dataset_vNN tag first
```

On 11/08 this rebuilt both snapshots in a fresh clone in 29 s, every file matching its manifest's SHA-256. To add a snapshot: copy its folder into `training-data/`, then `dvc add training-data/<snapshot>`, `dvc push`, and commit the `.dvc` file.

## Configuration

| Variable | Meaning |
|---|---|
| `ARXIV_CONTACT_EMAIL` | Contact address sent in the User-Agent, as arXiv asks (in `.env`, as for `ingest_papers`). Unset: no arXiv requests, every paper must be cached |
| `LLM_KEY_FILE` | The Gemini key, `llm-service-account.json` (default `/secrets/llm-service-account.json`, as for `/context-search`). No file there: no Gemini calls, every profile must be cached |
| `GIT_COMMIT` | The code's commit, recorded in the manifest (a Docker build argument, as in the other services; set it by hand outside Docker) |

## Design choices

- **Cleaning** (`ratings.py`; numbers from the dataset's commit `92b0fac`):
  - every column is read as text, since a file holding only new-style ids would turn `2410.10000` into the number `2410.1`;
  - version suffixes are dropped (none today);
  - rows without a time are dropped (8,783 of 774,092), since they can't be split by time;
  - ids in neither of arXiv's two formats are dropped (1: `1210.5670.pdf`); old-style ids such as `hep-th/9901001` are kept;
  - a repeated (user, paper) pair stops the run instead of being silently deduplicated (none today).
  - Result: 765,308 ratings from 13,348 users on 301,401 papers.
- **Splits** (`splits.py`; cutoff 2024-09-01), by user and by time, as the model will be used: evaluation users are people training never saw, scored on what they rated after the cutoff.
  - evaluation users (≥10 👍 before the cutoff, ≥1 👍 and ≥1 👎 after): profile = latest ≤15 👍 before the cutoff, rows = ratings after it; val or test by a SHA-256 hash of the user id (Python's `hash()` changes between runs);
  - everyone else trains on ratings from before the cutoff only, so training never sees a paper from the evaluation period with another user's label (this costs 32% of the training pairs): profile = first 15 👍 (93% of evaluation profiles have 15 papers, so training and evaluation see the same kind of profile), rows = the ratings after them, kept only with a 👍 and a 👎 among the rows;
  - ties in time are broken by paper id, so neither the input order nor a rerun changes the split;
  - `check()` runs on every output and stops the run if a rule is broken: a user in two splits, a profile paper among its rows or not older than them, a row on the wrong side of the cutoff, rows without a 👍 or a 👎;
  - result: 1,117 evaluation users (val 556, test 561), 4,054 training users with 187,105 rows (117,519 👍). `--sample N` keeps the N evaluation and N training users with the lowest hashes.
- **Titles and abstracts** (`metadata.py`) from the arXiv API (`export.arxiv.org/api/query`, `id_list`): 100 ids per request, 5 s apart (arXiv asks for 3 s), a contact address in the User-Agent, and up to 6 attempts, waiting 1, 2, 4, 8 and 16 min after a failure. arXiv rate-limits below its published rule: on 11/06, at one request every ~3.9 s, it answered 429 after 110 and after 199 requests, and 15 s and 30 s waits were not enough. The client is copied from `ingest_papers/arxiv_client.py`, since steps never import each other.
  - With these settings, the full run (11/06, 125,036 papers in 1,251 batches, 20:01–22:20) hit two rate limits, at 20:02 and at 21:03 (after a timeout); each time 3 attempts failed and the 4th, after waits of 1, 2 and 4 min, succeeded, so no batch needed more than 4 of the 6 attempts.
  - Cached in `<cache>/metadata.jsonl`, written after every request, so a rerun, or a run that stopped halfway, asks arXiv only for the missing papers. The 200-user sample (14,557 papers, 146 requests) took 9 min 21 s on 11/06; a rerun read them all from the cache in 1.6 s.
  - arXiv leaves out the ids it doesn't know. They are cached as `null` and stop the run, to be decided on rather than dropped silently (none so far). A whole batch missing is taken as a hiccup at arXiv and not cached.
  - On 11/06 the API answered 429 ("Rate exceeded.") to every request from one campus network and 200 from eduroam; the cause wasn't confirmed.
- **Profiles** (`profiles.py`): Gemini 3.5 Flash-Lite in `us` (not served in us-east4) reads the title and abstract of the user's profile papers, oldest first, and writes what the user would type into the app's "Research focus & methodology" box (`src/frontend/app/page.js`), so training, evaluation and the app see the same kind of text. Prompt `v1`: first person, one to three sentences, at most 60 words, no copied titles, authors or venues; temperature 0.
  - Cached in `<cache>/profiles.jsonl` by user, model, prompt version and the papers it was written from, written after every call: Gemini's output can change between calls, so the cache is what makes a snapshot rebuildable, and a rerun pays only for new users. A new prompt gets a new version and new profiles; a split that gives a user other papers (a new cutoff or profile size) writes theirs again. Profiles cached before 11/26 don't list their papers: they are used only with ADR 0024's cutoff, evaluation threshold and profile size.
  - Budget: the run stops once all cached profiles together cost $25 (the team's cap), at $0.30 / $2.50 per million input / output tokens.
  - 200-user sample, 11/06: 200 profiles in 3 min 17 s for $0.26 (≈3,800 input and 54 output tokens each); all in the first person, 23–56 words (median 42); one shares a 6-word phrase with a title ("alignment of deep neural networks with"), none copies one.
  - Full run, 11/06: 5,171 profiles (4,971 new) in 70 min, $6.58 in all; all in the first person, 19–58 words (median 42), no refusals, no two alike.
- **Snapshot** (`snapshot.py`):
  - ids carry their source, as everywhere in Rumi's data: `item_id` `arxiv:2410.01234`, `profile_id` `scholar_inbox:7318`. The `train` and `evaluate` steps read `profile_id`, `profile_text`, `title`, `abstract` and `label`;
  - rows sorted by user, time and paper, and written as ASCII-only JSON, so the same input gives the same bytes;
  - never overwritten: the run stops at the start if `--out` already holds a snapshot, and files are opened in exclusive mode; a new version gets a new name;
  - `manifest.json` is written last, so a folder without it is an incomplete snapshot;
  - it records the SHA-256 of the ratings file and of both caches as the run left them: with the parameters and the code commit, they fix every row (since 11/07; for `20261106-full` they are the caches uploaded on 11/07, `metadata.jsonl` `cc900a35…`, `profiles.jsonl` `decd0d00…`).
- **Calls only outside Vertex.** arXiv and Gemini are called only where their settings are given (a laptop's `.env` and key). On Vertex neither is set, so the step reads the bucket's caches and stops, saying what's missing, if they lack a paper or a profile. Why:
  - a pipeline run never spends money, never waits for arXiv, and needs no key or personal address in the image or the pipeline;
  - the data is fixed (dataset commit `92b0fac`), so the caches hold everything a run with the same parameters needs (checked 11/07: 159,493 papers and 5,171 profiles, none missing);
  - several runs at once only read the caches, so they can't overwrite each other's lines;
  - checked 11/07: with no address and no key, `--sample 100` rebuilt `20261106-200` byte for byte from today's larger caches in 1.6 s, and left the caches unchanged.
  - Cost: changing the data (profile size, prompt, cutoff, a new dataset release) needs one run outside Vertex first, to fill the caches.
- **No `rumi_common`.** This step writes to a GCS snapshot folder with its own manifest, not under `/data/`, and its rows are not one of the shared schemas. Like `src/pipeline/`, it doesn't need the shared code, which holds only what several services use.
- **`gs://` paths as files.** Vertex AI mounts the bucket at `/gcs/<bucket>/`, so the step reads and writes plain files there instead of using a storage client.
- **`ENTRYPOINT`, not `CMD`, in the Dockerfile.** The pipeline passes only arguments, which are appended to the entrypoint.
- **DVC at the repo root, in `training-data/`** (named like the bucket folder): not under `/data/`, which git ignores, so the `.dvc` files couldn't be committed; not under `src/`, the Docker build context, so every image build would send 450 MB to Docker. DVC runs through `uvx` at a pinned version, so nothing is installed, and its usage analytics are off in `.dvc/config`.
