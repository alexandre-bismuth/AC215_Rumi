# Image for the ingest_bluesky step. It is built from src/ so it can include common/:
#   docker build -f src/ingest_bluesky/Dockerfile -t ingest_bluesky src   (from the repository root)
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 app
WORKDIR /app/ingest_bluesky

# Dependencies first, so this layer is reused until they change.
COPY common /app/common
COPY ingest_bluesky/pyproject.toml ingest_bluesky/uv.lock ./
RUN uv sync --frozen --no-dev

COPY ingest_bluesky ./

# The git commit this image was built from, recorded in every run manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
CMD ["python", "main.py"]
