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

`make test` fails if any service's tests cover less than 50% of its code. Measured on `main` on 11/29 (the API with Postgres, as in CI):

| Service | Coverage |
|---|---|
| `api` | 94% |
| `common` | 99% |
| `ingest_papers` | 89% |
| `ingest_hn` | 93% (12/03) |
| `load_posts` | 97% (12/03) |
| `process_papers` | 84% |
| `index` | 99% (12/03, with Postgres) |
| `embed` | 84% |
| `prepare_data` | 86% |
| `train` | 89% |
| `pipeline` | 71% |
| `monitoring` | 75% |
| `loadtest` | 98% (its report and cost formula) |
| `deployment` | 100% (12/10: the cluster's Pulumi programs, against Pulumi's mocks; the names its manifests and deploy script use) |
