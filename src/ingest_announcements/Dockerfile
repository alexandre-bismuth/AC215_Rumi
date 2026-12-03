# Image for the ingest_announcements step. It is built from src/ so it can include common/:
#   docker build -f src/ingest_announcements/Dockerfile src   (from the repository root)
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

# The user the step runs as, and the tokenizer's folder, which it owns.
RUN useradd --create-home --uid 1000 app && install -d -o app /opt/hf
WORKDIR /app/ingest_announcements

# Dependencies first, so this layer is reused until they change.
COPY common /app/common
COPY ingest_announcements/pyproject.toml ingest_announcements/uv.lock ./
RUN uv sync --frozen --no-dev

# The Qwen3 tokenizer (a few MB), to count tokens as index's model does, with no network at run time.
ENV HF_HOME=/opt/hf
COPY ingest_announcements/download_tokenizer.py ingest_announcements/chunking.py ingest_announcements/extract.py ./
USER app
RUN python download_tokenizer.py
ENV HF_HUB_OFFLINE=1

COPY ingest_announcements ./

# The git commit this image was built from, recorded in every run manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "main.py"]
