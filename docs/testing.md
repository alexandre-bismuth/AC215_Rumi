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
make test                            # every service's unit and integration tests (CI runs this)
cd src/api && uv run pytest          # one service
cd src/api && uv run pytest tests/unit   # one kind

make app                             # the system tests: start the app, then in a second terminal
make test-system
```

- **Postgres tests** are skipped unless `TEST_DATABASE_URL` is set. CI sets it; locally, start a throwaway database as in [`src/api/README.md`](../src/api/README.md#run-without-docker-development).
- **System tests** stop with "start the app with `make app` first" when nothing answers. They save a profile for the development user, replacing the one typed in the app.

## Coverage

For one service, name each of its modules with `--cov` (here four of the API's); `--cov=.` would also count the test files:

```bash
cd src/api
uv run --with pytest-cov pytest --cov=main --cov=app_routes --cov=search --cov=search_client
```

There is no coverage threshold yet.
