# Image for one pipeline step. It is built from src/ so it can include common/:
#   docker compose build index
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 app
WORKDIR /app/index

# The embedding model (~1.2 GB) is downloaded once into the models volume, not into the image.
ENV HF_HOME=/models
RUN mkdir /models && chown app /models

# Dependencies first, so this layer is reused until they change.
COPY common /app/common
COPY index/pyproject.toml index/uv.lock ./
RUN uv sync --frozen --no-dev

COPY index ./

# The git commit this image was built from, recorded in every run manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
CMD ["python", "main.py"]
