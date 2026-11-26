# Testing

Three kinds of tests, as in the course's reference app (`cheese-app-ci-cd`):

| Kind | What it checks | Where |
|---|---|---|
| Unit | One module's functions, called directly, with fakes for everything outside it (no network, no database) | `src/<service>/tests/unit/` |
| Integration | Several parts together: routes through FastAPI's `TestClient`, SQL on a real Postgres | `src/<service>/tests/integration/` |
| System | The running app from outside, over HTTP: the frontend (http://localhost:3000) and the API (http://localhost:9000) | `tests/system/` |

A service with only one kind of test keeps them in `tests/`, until it gets the other kind too.

## What is tested

| Where | Tests | What they check |
|---|---|---|
| `src/common` | 6 unit | The data schemas (a round trip through a file, misspelled fields refused), the data paths, run manifests and their checksums |
| `src/ingest_papers` | 15 unit | The waits between arXiv requests (on a fake clock), downloads and normalization on saved files, whole runs with no network |
| `src/process_papers` | 13 unit | Reading arXiv's HTML, converting it with Docling, chunking, a whole run on a saved paper, offline |
| `src/index` | 3 unit | The rows it loads, and its requests to the embed service: at most 256 texts each, in order, from the right model |
| `src/embed` | 6 unit | Its routes: health, documents embedded without a prompt, profiles with the prompt training uses, oversized requests refused |
| `src/api` | 42 unit, 71 integration | Every route through `TestClient` (onboarding, digest, paper page, 👍/👎 and the saved vote coming back, email preview, `/search`, `/context-search`), with sign-in required or optional; sign-in tokens signed by a test key (expired, another project, another key, no email); live mode with a fake search; the accounts and search SQL on a real Postgres; the time-zone and `embed` token rules; the email's math as plain text |
| `src/pipeline` | 11 unit | The pipeline's steps and settings (GPU or CPU, reusing a snapshot) and the register step's rule |
| `src/train` | 18 unit | Training triplets and weights, NDCG and the baselines it is compared with |
| `src/prepare_data` | 37 unit | Cleaning the ratings, the train, validation and test split (with its leak checks), paper metadata and profiles with their caches and budget, the snapshot |
| `tests/system` | 8 system | The running app (sign-in optional, as in `make app`): API health, the onboarding and digest pages, a paper's page, the not-found page (a real 404), the email preview, a 👍 shown pressed on the paper page, a blank profile refused |

The frontend has no unit tests: the system tests load its pages.

## Where a new test goes

- It needs the app started by `make app`: **system**.
- It goes through a route (`TestClient`) or needs a real Postgres: **integration**.
- Otherwise: **unit**.
- A file goes in `integration/` if any of its tests does, so that the tests sharing its fakes stay together.
- Test file names must be unique within a service: pytest imports `unit/test_x.py` and `integration/test_x.py` under the same name, and refuses the second.

## Run

```bash
make test                            # every service's unit and integration tests, with coverage
cd src/api && uv run pytest          # one service
cd src/api && uv run pytest tests/unit   # one kind

make app                             # the system tests: start the app, then in a second terminal
make test-system
```

- **Postgres tests** are skipped unless `TEST_DATABASE_URL` is set. CI sets it; locally, start a throwaway database as in [`src/api/README.md`](../src/api/README.md#run-without-docker-development).
- **System tests** stop with "start the app with `make app` first" when nothing answers. They save a profile for the development user, replacing the one typed in the app.

## Coverage

`make test` prints each service's coverage table, and fails when a service's tests cover under 50% of its own code (test files left out). Each service sets this in its `pyproject.toml` (`[tool.coverage]`):

```bash
cd src/api && uv run pytest --cov                            # one service, as make test runs it
cd src/api && uv run pytest --cov --cov-report=term-missing  # plus the lines no test runs
```

Without `--cov` (one test file, one kind), nothing is measured and the 50% check doesn't apply.

## CI

On every pull request and every push to main, GitHub Actions ([`ci.yml`](../.github/workflows/ci.yml)) runs three jobs side by side:

| Job | What it runs |
|---|---|
| `python` | `make lint`, then `make test` with a throwaway Postgres, so the Postgres tests run too. The coverage tables are in the job's log |
| `frontend` | In `src/frontend`: `npm ci`, `npm run lint` (ESLint), `npm run build` |
| `app` | `make setup`, then builds and starts `db`, `api` and `frontend` with Docker Compose, and runs `make test-system` against them |

The `app` job serves example papers (`SEARCH_MODE=mock`): CI has no key for the GPU embed service, and the CPU embed image is too big for the runner.

The deploys ([`deploy-app.yml`](../.github/workflows/deploy-app.yml), [`deploy-embed.yml`](../.github/workflows/deploy-embed.yml)) run the same three jobs first, on the commit they deploy, and deploy nothing unless they pass.
