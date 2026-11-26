# Image for the embed service, built from src/ like the others. It isn't in Compose (it runs on a
# Cloud Run GPU); build and push it with docker buildx, see src/embed/README.md.
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

# The user the service runs as, and the model's folder, which it owns.
RUN useradd --create-home --uid 1000 app && install -d -o app /opt/hf
WORKDIR /app/embed

# Dependencies first, so this layer is reused until they change. No rumi_common: the service
# reads no data files. No uv cache: it would stay in the image.
COPY embed/pyproject.toml embed/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache

# The model weights live in the image, so a Cloud Run cold start doesn't fetch 1.2 GB from
# Hugging Face; offline afterwards, so the service never uses the network. Downloaded as the
# service's user, so the files are its own.
ENV HF_HOME=/opt/hf
COPY embed/download_model.py embed/main.py ./
USER app
RUN python download_model.py
ENV HF_HUB_OFFLINE=1

COPY embed ./

# The git commit this image was built from, reported to index for its manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

# Serves on $PORT, which Cloud Run sets (8080 by default).
CMD ["python", "main.py"]
