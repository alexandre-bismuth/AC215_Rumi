# The git commit the images are built from, recorded in every run manifest.
# "-dirty" means git status shows changes, including new files not committed yet.
export GIT_COMMIT := $(shell git rev-parse --short HEAD)$(if $(shell git status --porcelain),-dirty)

# Build every image, run the pipeline, then keep the app running.
run:
	mkdir -p data ../secrets
	docker compose up --build

# Only the app (api and frontend, plus db for /search), without the pipeline.
app:
	mkdir -p ../secrets
	docker compose up --build api frontend

# Each service's tests. Add a line for every new service.
test:
	cd src/common && uv run pytest
	cd src/ingest_papers && uv run pytest
	cd src/process_papers && uv run pytest
	cd src/index && uv run pytest
	cd src/embed && uv run pytest
	cd src/api && uv run pytest
	cd src/pipeline && uv run pytest
	cd src/train && uv run pytest
	cd src/prepare_data && uv run pytest

# The running app, called over HTTP: start it with `make app` first (docs/testing.md).
test-system:
	cd tests/system && uv run pytest

lint:
	uvx ruff@0.17.0 check src templates tests
	uvx ruff@0.17.0 format --check src templates tests
