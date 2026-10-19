# Rumi

Rumi keeps academics up to date with new research. Every day it picks the papers that matter in your field and the ones that fit your own work, explains why, and once a week emails the best of them.

AC215 (MLOps), Harvard, Fall 2026: Alexandre Bismuth, Jackson Isidor, Rachel Wang, Iris Wu.

## Milestone 2

| Deliverable | Where |
|---|---|
| App wireframes | [`docs/wireframes/`](docs/wireframes/) |
| One container per step, each with a Dockerfile and a uv `pyproject.toml` | `src/<service>/` |
| One-command pipeline | `make run` ([`docker-compose.yml`](docker-compose.yml)) |
| Pipeline documentation and exact run instructions | [Pipeline](#pipeline), [Setup](#setup), [Run](#run) |
| Data versioning | Run manifests, see [Data and versions](#data-and-versions) |
| Retrieval example: query → retrieved context, with logs | *coming* |
| Pipeline logs and a sample input → output | *coming* |
| Screenshot of the running containers | *coming* |
| App skeleton: UI talking to the API | `make run`, then http://localhost:3000 ([`src/frontend/`](src/frontend/), [`src/api/`](src/api/)) |

## How it works

```mermaid
flowchart LR
    arxiv[(arXiv)] --> ingest[ingest_papers<br/>download new papers]
    ingest --> process[process_papers<br/>text, chunks, figures]
    process --> index[index<br/>embed chunks]
    index --> db[(Postgres<br/>+ pgvector)]
    db --> api[api<br/>FastAPI :9000]
    api --> frontend[frontend<br/>Next.js :3000]
```

- **Pipeline:** each step runs in its own container, once per day of papers. Steps pass data only through files in `data/`, so each can be run, tested and replaced on its own.
- **Search:** chunks are embedded with Qwen3-Embedding-0.6B and stored in Postgres with pgvector, which combines semantic and keyword search in one query.
- **App:** the API ranks the day's papers against what the user wrote about their research; the frontend shows them as a daily digest.

## Pipeline

`make run` starts the containers below. Each step runs once and exits, and the next step starts only if it succeeded. Steps share data only through files in `data/` (mounted at `/data` in every container), and each one processes the day of papers set by `RUMI_DAY` in `.env`.

| Order | Container | What it does | Reads | Writes |
|---|---|---|---|---|
| | `db` | Postgres 17 with pgvector: stores the papers and their embedded chunks. Keeps running | | Docker volume `pgdata` |
| 1 | [`ingest_papers`](src/ingest_papers/) | Lists the day's cs.CL papers on arXiv, then downloads each paper's HTML, or its PDF if it has no HTML | arXiv (`export.arxiv.org`) | `raw/arxiv/<day>/`, `normalized/items/arxiv/<day>.jsonl` |
| 2 | [`process_papers`](src/process_papers/) | Converts each paper with Docling, cuts it into chunks of at most 512 tokens, and lists its figures. Works offline | Step 1's files | `derived/chunks/<day>.jsonl`, `derived/figures/<day>.jsonl` |
| 3 | [`index`](src/index/) | Embeds each chunk with Qwen3-Embedding-0.6B on a cloud GPU (an NVIDIA L4 on Cloud Run), then loads the papers and chunks into `db` | The items (step 1) and chunks (step 2) | Tables `items` and `chunks` in `db` |

Each step also writes a manifest of what it read and wrote (see [Data and versions](#data-and-versions)). Each container's README, linked above, details its inputs and outputs, settings, design choices and known limits.

**Time.** A first timing test on an Apple M4 Pro laptop (Docker with 14 CPUs and 8 GB of memory) with the 2 newest papers of 2026-10-09 (`RUMI_MAX_PAPERS=2`). The `index` row was measured later, once the GPU service was ready, from an Apple M1 laptop:

| Stage | Time | Result |
|---|---|---|
| Building the images (first run only) | 7 min | Images for the three steps, plus Postgres's |
| `ingest_papers` | 1 min, mostly waiting for arXiv's API | 2 papers, both as HTML |
| `process_papers` | 6 s | 267 chunks, 7 figures |
| `index` | 7 s, plus ~45 s to wake the GPU service if it has scaled to zero | 2 papers and 267 embedded chunks in Postgres |

A whole day (112 papers) takes about 8 minutes to download and 2.5 minutes to process (see the steps' READMEs). `index` then takes under 5 minutes: 41 s to wake the GPU service, 3.5 minutes to embed the 2.8M tokens of 10,197 chunks (13,800 tokens/s), and 35 s to load them into Postgres. On a smaller laptop (Apple M1, Docker with 8 CPUs and 3.8 GB of memory), the same day took 2 minutes to download and 15 to process, 11 of them on the 7 papers that only have a PDF.

## Repository layout

```
docker-compose.yml     every service; `make run` starts them all
Makefile               make run, make test, make lint
.env.example           pipeline settings, copied to .env
src/
  common/              shared code: schemas, data paths, run manifests (a package, not a container)
  ingest_papers/       arXiv → raw downloads + normalized items
  process_papers/      raw papers → chunks + figures
  index/               chunks → embeddings in Postgres + pgvector
  api/                 FastAPI backend
  frontend/            Next.js web app
templates/
  python-service/      starting point for a new Python service
docs/
  wireframes/          app screens
data/                  pipeline data (created on the first run, never committed)
```

## Setup

You need Docker Desktop (with Compose v2), git and make, and about 10 GB of free disk space for the images and Docker's build cache. We run it with 8 GB of memory for Docker. [uv](https://docs.astral.sh/uv/) is only needed to run tests or code outside Docker.

```bash
git clone https://github.com/alexandre-bismuth/AC215-RUMI.git
cd AC215-RUMI
mkdir -p ../secrets                                    # secrets, kept outside the repo
openssl rand -hex 16 > ../secrets/postgres_password   # the local database's password
cp .env.example .env                                   # then set ARXIV_CONTACT_EMAIL
```

The database reads `postgres_password` only when it is first created, so run the `openssl` line once. To change the password later, delete the database with `docker compose down -v`, then run again.

`index` embeds the chunks on our GPU service, which accepts only authorized Google accounts. In Docker, it uses the key of a service account allowed only to call that service: put it at `../secrets/embed-invoker.json` (ask the team for it). Run outside Docker, it uses your own Google login instead, after `gcloud auth application-default login` once. Without either, add `EMBED_URL=` to `.env` to embed on this machine's CPU: the same model, but about 2 hours for a whole day on a laptop.

## Run

```bash
make run
```

This builds the images (7 minutes the first time, then only what changed), starts `db`, and runs the three steps in order. Each container's log lines start with its name. A step ends with `wrote /data/manifests/<step>/<run_id>.json`, then `<step>-1 exited with code 0`. Once `index` has exited, the pipeline is done; `db`, `api` and `frontend` keep running until you press Ctrl-C.

**Open the app** at http://localhost:3000: its footer says "API connected" when the web app reaches the API. The API's routes are listed at http://localhost:9000/docs. To start only the app, without the pipeline: `docker compose up --build api frontend`.

For a quick test, set `RUMI_MAX_PAPERS=2` in `.env` first (times in [Pipeline](#pipeline)).

Use `make run` rather than `docker compose up`: it also records the git commit the images were built from (otherwise manifests say `"unknown"`). Commit before a run you want to keep: uncommitted changes are recorded as `<commit>-dirty`.

**Check the results**, in a second terminal while `db` runs (or after `docker compose up -d db`):

```bash
ls data/manifests/*/                                     # one manifest per step run
docker compose exec db psql -U rumi -c "SELECT count(*) FROM items" -c "SELECT count(*) FROM chunks"
```

**Run again:** `make run` re-runs every step. Files already downloaded are not fetched again, and `index` replaces the day's rows in `db`.

**Run one step on its own**, with the images built by the last `make run`:

```bash
docker compose run --rm --no-deps process_papers                    # --no-deps: skip the steps before it
docker compose up -d db && docker compose run --rm --no-deps index   # index also needs db
```

Then run the steps after it too, so their outputs come from the new files.

**Stop:**

```bash
docker compose down      # remove the containers; data/ and the database are kept
docker compose down -v   # also delete the Docker volumes, including the database
```

While `db` runs, Postgres is reachable from this laptop at `localhost:5432` (user and database `rumi`, password in `../secrets/postgres_password`).

## Data and versions

All pipeline data lives in `data/` (mounted at `/data` in every container). Each run processes every cs.CL paper submitted on `RUMI_DAY` (112 on 2026-10-09); `RUMI_MAX_PAPERS` caps it for quick tests. Dates are the papers' submission day, so re-running a day rewrites the same files.

| Layer | Path | Contents |
|---|---|---|
| raw | `raw/<source>/<day>/` | Downloads exactly as received (API responses, HTML, PDF) |
| normalized | `normalized/items/<source>/<day>.jsonl` | One `Item` per line (title, abstract, authors, …) |
| derived | `derived/chunks/<day>.jsonl`, `derived/figures/<day>.jsonl` | Chunks to embed; figures (caption, and the image's arXiv address or a file path) |
| manifests | `manifests/<step>/<run_id>.json` | One per step run |

The database tables (`items`, `chunks`) live in the Docker volume `pgdata`, not in `data/`.

**Which data version each container used** is recorded in a manifest that every successful step run writes, and never overwrites. This one is from the 2-paper run in [Pipeline](#pipeline) (checksums shortened):

```json
{
  "run_id": "process_papers-20261018T001057Z",
  "step": "process_papers",
  "started_at": "2026-10-18T00:10:57.260649+00:00",
  "finished_at": "2026-10-18T00:10:59.692492+00:00",
  "code_version": "4677a5b",
  "params": {
    "day": "2026-10-09",
    "tokenizer": "Qwen/Qwen3-Embedding-0.6B@97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    "max_tokens": 512,
    "path_allowance": 48,
    "drop_sections": ["references", "bibliography"],
    "docling": "2.140.0"
  },
  "inputs": [
    {"path": "normalized/items/arxiv/2026-10-09.jsonl", "sha256": "7445be2a…", "records": 2},
    {"path": "raw/arxiv/2026-10-09", "sha256": "cdc8e100…"}
  ],
  "outputs": [
    {"path": "derived/chunks/2026-10-09.jsonl", "sha256": "afbb2ee6…", "records": 267},
    {"path": "derived/figures/2026-10-09.jsonl", "sha256": "15cce95e…", "records": 7}
  ]
}
```

- `code_version` is the git commit the image was built from (`-dirty` if there were uncommitted changes).
- Each file is identified by its checksum. A folder, such as a day of raw downloads, gets one checksum covering all its files. A step's input checksums are the output checksums of the run that wrote those files, so the manifests chain back to the raw downloads.
- What each container reads, and the versions it records in `params`:

  | Container | Reads | `params` |
  |---|---|---|
  | `ingest_papers` | arXiv: the day's listing, then each paper at the version listed (`<id>v<n>`), so a re-run gets the same files even if the authors post a new version. It has no input file: the checksum of the raw folder it writes pins down what it downloaded | Day, categories, `max_papers` |
  | `process_papers` | The items file and raw folder written by `ingest_papers` | Tokenizer (model and revision), chunking settings, Docling version |
  | `index` | The items and chunks files | Embedding model, revision, dtype, dimensions. Its outputs are row counts, not files |

- Every record, and every database row, carries the `run_id` of the run that wrote it, so any output leads to its manifest:

  ```bash
  ls -t data/manifests/index/ | head -1                                         # the latest index run
  docker compose exec db psql -U rumi -c "SELECT DISTINCT run_id FROM chunks"   # the run that loaded the rows
  ```

- Because of that `run_id`, a re-run writes new checksums even when the content is the same.
- Fixed training and evaluation datasets (Milestone 3) will be versioned with DVC.

## Development

**Add a Python service:**

```bash
cp -R templates/python-service src/<name>
# replace my_step / my-step with <name> in its Dockerfile, pyproject.toml, main.py and README.md
cd src/<name> && uv lock
```

Then add it to `docker-compose.yml` and to the table in [Pipeline](#pipeline), and add a `make test` line for it:

```yaml
  <name>:
    build:
      context: ./src                                 # so the image can include common/
      dockerfile: <name>/Dockerfile
      args: { GIT_COMMIT: "${GIT_COMMIT:-unknown}" } # the code version in its manifests
    env_file: .env
    volumes: ["./data:/data", "../secrets:/secrets:ro"]
    depends_on:                                      # start after the step before it succeeds
      <previous_step>: { condition: service_completed_successfully }
```

**Rules every service follows:**
- Python 3.12 with uv, one container per step, running as a non-root user.
- Services import only `rumi_common` and their own code, never another service.
- Data paths come from `rumi_common.paths`, and every step run writes a manifest.
- Secrets are never committed: they live in `../secrets/`, mounted read-only at `/secrets`.

**Checks:** `make test` runs the tests (add a line for each new service) and `make lint` checks style with ruff. CI runs both on every pull request.
