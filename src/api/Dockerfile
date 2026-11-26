# Image for the API, built from src/ like the others:
#   docker compose build api
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 app
WORKDIR /app/api

# Dependencies first, so this layer is reused until they change. No rumi_common: the API reads
# the index's tables directly (search.py), not the pipeline's files.
COPY api/pyproject.toml api/uv.lock ./
RUN uv sync --frozen --no-dev

COPY api ./

# The git commit this image was built from.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
# Serves on $PORT, which Cloud Run sets (--port 9000 in deploy-app.yml); 9000 if unset (main.py).
CMD ["python", "main.py"]
