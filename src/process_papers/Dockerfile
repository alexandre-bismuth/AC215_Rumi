# Image for the process_papers step. It is built from src/ so it can include common/:
#   docker compose build process_papers
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

# The user the step runs as, and the models' folders, which it owns.
RUN useradd --create-home --uid 1000 app && install -d -o app /opt/hf /opt/docling-models
WORKDIR /app/process_papers

# Dependencies first, so this layer is reused until they change (PyTorch is the CPU build).
COPY common /app/common
COPY process_papers/pyproject.toml process_papers/uv.lock ./
RUN uv sync --frozen --no-dev

# Models next: Docling's PDF models and the Qwen3 tokenizer, so runs need no network. Downloaded
# as the step's user, so the files are its own.
ENV HF_HOME=/opt/hf DOCLING_ARTIFACTS_PATH=/opt/docling-models
COPY process_papers/download_models.py process_papers/chunking.py ./
USER app
RUN python download_models.py
ENV HF_HUB_OFFLINE=1

COPY process_papers ./

# The git commit this image was built from, recorded in every run manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

CMD ["python", "main.py"]
