# Image for the "prepare data" step of the training pipeline (ADR 0022). Built from src/;
# Vertex AI runs amd64, so on an Apple-silicon Mac:
#   docker build --platform linux/amd64 -f prepare_data/Dockerfile src/
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 app
WORKDIR /app/prepare_data

# Dependencies first, so this layer is reused until they change.
COPY prepare_data/pyproject.toml prepare_data/uv.lock ./
RUN uv sync --frozen --no-dev

COPY prepare_data ./

# The git commit this image was built from, recorded in the snapshot's manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
# ENTRYPOINT, not CMD: the pipeline passes only arguments (--out ...), which are appended to
# the ENTRYPOINT. With CMD, they would replace the whole command.
ENTRYPOINT ["python", "main.py"]
