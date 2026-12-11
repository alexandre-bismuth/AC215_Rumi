# Testing

## Tools

| Tool | Used for |
|---|---|
| pytest, with pytest-cov | Python tests (unit, integration, system) and their coverage |
| Playwright | End-to-end tests in a real browser |
| Ruff | Python lint and format check |
| ESLint | Frontend lint |
| `next build` | Frontend production build |

## Test layout

| Kind | What it covers | Where |
|---|---|---|
| Unit | One module's functions, with everything outside faked | `src/<service>/tests/unit/` (or `tests/`) |
| Integration | API routes through FastAPI's `TestClient`, and SQL on a real Postgres | `src/<service>/tests/integration/` |
| System | The running app over HTTP: API health, pages, a vote | `tests/system/` |
| End-to-end | A browser clicking through the running app, at desktop and phone width | `src/frontend/e2e/` |

## Run the tests by hand

Unit and integration tests, with coverage:

```bash
make test                               # every service
cd src/api && uv run pytest             # one service
```

The Postgres tests run only with a test database:

```bash
docker run -d --name rumi-testdb -e POSTGRES_PASSWORD=test -p 5433:5432 pgvector/pgvector:0.8.5-pg17
TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres make test
```

System and end-to-end tests, with the app running (`make app` in another terminal):

```bash
make test-system
make test-e2e
```

Lint and build:

```bash
make lint
cd src/frontend && npm ci && npm run lint && npm run build
```

## CI

GitHub Actions ([`ci.yml`](../.github/workflows/ci.yml)) runs on every pull request and every push to `main`:

| Job | What it runs |
|---|---|
| `python` | Ruff, then every service's unit and integration tests with coverage, on a test Postgres |
| `frontend` | ESLint, then `next build` |
| `app` | Starts the app with Docker Compose, then the system and end-to-end tests |

The deploys run the same jobs first, and deploy only if they pass.

## Coverage

`make test` fails if any service's tests cover less than 70% of its lines, the course's minimum. New services copy the gate from `templates/python-service/`. Measured by CI on `main` on 12/10 (150eb99), the API and `index` with Postgres; `monitoring` and `ingest_papers` after two new tests each:

| Service | Coverage | Service | Coverage |
|---|---|---|---|
| `api` | 94% | `index` | 99% |
| `common` | 99% | `embed` | 84% |
| `ingest_papers` | 96% | `pipeline` | 94% |
| `ingest_hn` | 93% | `train` | 89% |
| `ingest_bluesky` | 97% | `prepare_data` | 86% |
| `ingest_announcements` | 98% | `monitoring` | 98% |
| `load_posts` | 97% | `loadtest` | 98% |
| `daily_run` | 98% | `process_papers` | 84% |
| `deployment` | 100% | | |

`deployment` is the cluster's Pulumi programs, run against Pulumi's mocks, with the names its manifests and deploy script use.

Without a test Postgres, the API and `index` skip their database tests and read lower (68% and 76%): run them as in [Run the tests by hand](#run-the-tests-by-hand).

### What is not tested, and why

Every function below is left out on purpose: it needs a GPU, a real model, a paid API or a live cloud service, or it is a script's command line around functions that are tested. Lines a function misses only on an error path are not listed.

| Service | Not tested | Why | What is tested instead |
|---|---|---|---|
| `process_papers` | `download_models.py` (all of it); `chunking.py`: `load_tokenizer` | Download or load the real Docling models (~670 MB) and the Qwen3 tokenizer | The build itself: the step runs offline afterwards; chunking and the run with an in-memory word tokenizer |
| `process_papers` | `convert.py`: `convert_pdf`, `pdf_figures`; `main.py`: `pdf_figures` | PDF conversion runs Docling's layout models: minutes per paper on a CPU | HTML conversion with real Docling on a small page; the run's failure rules with Docling's output faked |
| `embed` | `main.py`: `load_model`, the start-up that calls it | Loads the real Qwen3-Embedding weights (1.2 GB) | The routes, input limits and prompts, with a fake model |
| `train` | `train.py`: `main` | A real training run: minutes of GPU on the 0.6B model | The data, batching and checkpoint functions it calls ([`src/train/README.md`](../src/train/README.md#tests)) |
| `prepare_data` | `main.py`: `main`; `profiles.py`: `gemini_client` | `main` reads the full ratings and the bucket's caches, and writes a snapshot; `gemini_client` builds the real Vertex AI client | Each step it chains: cleaning, the split and its leakage check, metadata, profiles, the manifest |
| `api` | `compare_retrieval.py`: `main` and the calls to Gemini and `embed` it makes | An offline experiment: one run costs real Gemini and GPU | Choosing each user's pool and the scoring (NDCG@5) |
| `api` | `example_front_page.py`: `main` | Builds the landing page's example from the database and `embed`, run by hand | How papers go to topics and fill the page, and the summary line |
| `api` | `search.py`, `context_search.py`, `grep_search.py`: the `python <file>.py` command lines | Hand-run tools around the tested functions | `search()`, `context_search()` and `grep_search()` themselves |
| every service | `if __name__ == "__main__":` | Only starts the step | The function it calls |

System tests (`tests/system/`) and the browser tests cover the running app end to end, which none of the coverage numbers count.
