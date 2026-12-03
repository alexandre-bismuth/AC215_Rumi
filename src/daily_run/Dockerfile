# Image for the retention job (retention.py). It is built from src/ so it can include common/:
#   docker build -f daily_run/Dockerfile src
# jobs.py and run.py run on GitHub's runner, not in this image.
FROM python:3.12-slim-bookworm
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /bin/uv

# Print logs immediately; put the dependencies in /opt/venv and use them by default.
ENV PYTHONUNBUFFERED=1 UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"

RUN useradd --create-home --uid 1000 app
WORKDIR /app/daily_run

# Dependencies first, so this layer is reused until they change.
COPY common /app/common
COPY daily_run/pyproject.toml daily_run/uv.lock ./
RUN uv sync --frozen --no-dev

COPY daily_run ./

# The git commit this image was built from, recorded in every run manifest.
ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=$GIT_COMMIT

USER app
CMD ["python", "retention.py"]
