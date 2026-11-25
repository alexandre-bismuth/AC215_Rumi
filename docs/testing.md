# Testing

Three kinds of tests, as in the course's reference app (`cheese-app-ci-cd`):

| Kind | What it checks | Where |
|---|---|---|
| Unit | One module's functions, called directly, with fakes for everything outside it (no network, no database) | `src/<service>/tests/unit/` |
| Integration | Several parts together: routes through FastAPI's `TestClient`, SQL on a real Postgres | `src/<service>/tests/integration/` |
| System | The running app from outside, over HTTP: the frontend (http://localhost:3000) and the API (http://localhost:9000) | `tests/system/` |

A service with only one kind of test keeps them in `tests/`, until it gets the other kind too.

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
