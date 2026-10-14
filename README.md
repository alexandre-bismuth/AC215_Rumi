# Rumi

Rumi keeps academics up to date with new research. Every day it picks the papers that matter in your field and the ones that fit your own work, explains why, and once a week emails the best of them.

AC215 (MLOps), Harvard, Fall 2026: Alexandre Bismuth, Jackson Isidor, Rachel Wang, Iris Wu.

## Milestone 2

| Deliverable | Where |
|---|---|
| App wireframes | [`docs/wireframes/`](docs/wireframes/) |
| One container per step, each with a Dockerfile and a uv `pyproject.toml` | `src/<service>/` |
| One-command pipeline | `make run` ([`docker-compose.yml`](docker-compose.yml)) |
| Data versioning | Run manifests, see [Data and versions](#data-and-versions) |
| Retrieval example: query → retrieved context, with logs | *coming* |
| Pipeline logs and a sample input → output | *coming* |
| Screenshot of the running containers | *coming* |
| App skeleton: UI talking to the API | *coming* |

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

You need Docker Desktop (with Compose v2), git and make. [uv](https://docs.astral.sh/uv/) is only needed to run tests or code outside Docker.

```bash
git clone https://github.com/alexandre-bismuth/AC215-RUMI.git
cd AC215-RUMI
mkdir -p ../secrets                                    # secrets, kept outside the repo
openssl rand -hex 16 > ../secrets/postgres_password   # the local database's password
cp .env.example .env                                   # then set ARXIV_CONTACT_EMAIL
```

## Run

```bash
make run                                        # build all images, run the pipeline, keep the app running
docker compose run --rm --build ingest_papers   # run one service on its own
docker compose down                             # stop everything; data and the database are kept
```

Use `make run` rather than `docker compose up`: it also records the git commit the images were built from (otherwise manifests say `"unknown"`).

While it runs:

| Service | Address |
|---|---|
| Web app | http://localhost:3000 |
| API | http://localhost:9000 (interactive docs at `/docs`) |
| Postgres | `localhost:5432`, user and database `rumi`, password in `../secrets/postgres_password` |

## Data and versions

All pipeline data lives in `data/` (mounted at `/data` in every container). Each run processes every cs.CL paper submitted on `RUMI_DAY` (112 on 2026-10-09); `RUMI_MAX_PAPERS` caps it for quick tests. Dates are the papers' submission day, so re-running a day rewrites the same files.

| Layer | Path | Contents |
|---|---|---|
| raw | `raw/<source>/<day>/` | Downloads exactly as received (API responses, HTML, PDF) |
| normalized | `normalized/items/<source>/<day>.jsonl` | One `Item` per line (title, abstract, authors, …) |
| derived | `derived/chunks/<day>.jsonl`, `derived/figures/` | Chunks to embed, figures to show |
| manifests | `manifests/<step>/<run_id>.json` | One per step run |

**Which data version each container used** is recorded in a manifest that every successful step run writes, and never overwrites:

```json
{
  "run_id": "process_papers-20261014T213000Z",
  "step": "process_papers",
  "code_version": "3f2c1ab",
  "params": {"day": "2026-10-09"},
  "inputs": [{"path": "normalized/items/arxiv/2026-10-09.jsonl", "sha256": "9b1e…", "records": 20}],
  "outputs": [{"path": "derived/chunks/2026-10-09.jsonl", "sha256": "41c7…", "records": 1438}]
}
```

- `code_version` is the git commit the image was built from (`-dirty` if there were uncommitted changes).
- Each file is identified by its checksum. A folder, such as a day of raw downloads, gets one checksum covering all its files.
- Every record carries the `run_id` of the run that wrote it, so any output leads to its manifest, whose inputs lead to the runs before it, back to the raw downloads.
- Models used (e.g. the embedding model and its revision) are listed in `params`.
- Fixed training and evaluation datasets (Milestone 3) will be versioned with DVC.

## Development

**Add a Python service:**

```bash
cp -R templates/python-service src/<name>
# replace my_step / my-step with <name> in its Dockerfile, pyproject.toml, main.py and README.md
cd src/<name> && uv lock
```

Then add it to `docker-compose.yml` and add a `make test` line for it:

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
