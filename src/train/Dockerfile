# Image for the train and evaluate steps of the training pipeline (src/pipeline/), run on
# Vertex AI with one L4 GPU. Built from src/ like the others; build and push it with docker buildx, see README.md.
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
# Vertex AI mounts the GPU driver in /usr/local/nvidia; without this, torch can't find the GPU
# (ADR 0027).
ENV LD_LIBRARY_PATH=/usr/local/nvidia/lib64:/usr/local/nvidia/lib

RUN useradd --create-home --uid 1000 app
WORKDIR /app/train

# Dependencies first, so this layer is reused until they change. On linux/amd64 the torch wheel
# bundles CUDA, which is what the L4 needs.
COPY train/pyproject.toml train/uv.lock ./
RUN uv sync --frozen --no-dev

COPY train/train.py train/evaluate.py ./

# The git commit this image was built from, recorded in the run's manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
# ENTRYPOINT, not CMD: the pipeline passes the step's arguments (--data, --out, ...), which are
# appended to an ENTRYPOINT but would replace a CMD. The evaluate step uses the same image with
# its command set to `python evaluate.py`.
ENTRYPOINT ["python", "train.py"]
