# The git commit the images are built from, recorded in every run manifest.
# "-dirty" means git status shows changes, including new files not committed yet.
export GIT_COMMIT := $(shell git rev-parse --short HEAD)$(if $(shell git status --porcelain),-dirty)

# Firebase's web key, for signing in on this laptop: in ../secrets, never in the repository (README,
# Setup). Without it, sign-in is off and everyone is the development user.
export FIREBASE_API_KEY ?= $(shell cat ../secrets/firebase_api_key 2>/dev/null)

# The example day that make app loads into a new database: the 112 papers of 2026-10-09, already
# indexed, with their figures (built by src/index/example_day.sh). Public; checked against its SHA-256.
EXAMPLE_DAY := data/example-day/2026-10-09-v3.sql.gz
EXAMPLE_DAY_SHA256 := 3a0c5db16771ce6687fb1605e60263f9e536ec5c5454ee200edeefabc118196d

# Build every image, run the pipeline, then keep the app running.
run: setup
	mkdir -p data
	docker compose up --build

# Only the app (api and frontend, plus db for /search), without the pipeline. Without the GPU key,
# the embed service runs here on the CPU, and the banner says so.
app: setup
ifeq ($(wildcard ../secrets/embed-invoker.json),)
	@cat src/api/cpu_embed_banner.txt
	EMBED_URL=http://embed:8080 docker compose up --build api frontend embed
else
	docker compose up --build api frontend
endif

# The files make run and make app need, each made only if missing. CI makes them too (ci.yml).
setup: .env ../secrets/postgres_password $(EXAMPLE_DAY)

# Made on the first run, never overwritten (README, Setup).
.env:
	cp .env.example .env
../secrets/postgres_password:
	mkdir -p ../secrets
	openssl rand -hex 16 > $@

# Downloaded once. Saved under its own name only once checked, so a broken download is retried.
# Older versions are removed first: db loads every file in the folder.
$(EXAMPLE_DAY):
	mkdir -p data/example-day
	rm -f data/example-day/*.sql.gz
	curl -fL -o $@.part https://storage.googleapis.com/rumi-ac215-public/example-day/$(notdir $@)
	echo "$(EXAMPLE_DAY_SHA256)  $@.part" | shasum -a 256 -c
	mv $@.part $@

# Each service's tests, with their coverage: a service whose tests cover under 50% of its code
# fails (its pyproject.toml, [tool.coverage]). Add a line for every new service.
test:
	cd src/common && uv run pytest --cov
	cd src/ingest_papers && uv run pytest --cov
	cd src/ingest_hn && uv run pytest --cov
	cd src/ingest_bluesky && uv run pytest --cov
	cd src/ingest_announcements && uv run pytest --cov
	cd src/load_posts && uv run pytest --cov
	cd src/daily_run && uv run pytest --cov
	cd src/process_papers && uv run pytest --cov
	cd src/index && uv run pytest --cov
	cd src/embed && uv run pytest --cov
	cd src/api && uv run pytest --cov
	cd src/pipeline && uv run pytest --cov
	cd src/train && uv run pytest --cov
	cd src/prepare_data && uv run pytest --cov
	cd src/monitoring && uv run pytest --cov
	cd src/loadtest && uv run pytest --cov
	cd src/deployment && uv run pytest --cov

# The running app, called over HTTP: start it with `make app` first (docs/testing.md).
test-system:
	cd tests/system && uv run pytest

# Browser tests (src/frontend/e2e) against the app make app started, at desktop and phone width.
test-e2e:
	cd src/frontend && npx playwright install chromium && npm run test:e2e

lint:
	uvx ruff@0.17.0 check src templates tests
	uvx ruff@0.17.0 format --check src templates tests
