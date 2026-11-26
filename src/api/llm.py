"""Every Gemini call of the app's features goes through here (ADR 0050).

Two uses, each with its own model and thinking level in the environment:
- "suggest": headlines, summaries, suggested topics and questions (SUGGEST_MODEL, SUGGEST_THINKING);
- "chat": the paper chat (CHAT_MODEL, CHAT_THINKING).

On a laptop the key is ../secrets/llm-service-account.json (mounted at /secrets); on Cloud Run, the
service's own account. Without either, or without a model set, `Unavailable` is raised and the
caller falls back (a fresh clone and CI have no key). Each call logs its tokens, never the text.
"""

import functools
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path

import google.auth
from google import genai
from google.genai import types
from google.oauth2 import service_account

log = logging.getLogger(__name__)

KEY_FILE = os.environ.get("LLM_KEY_FILE", "/secrets/llm-service-account.json")
USES = {"suggest": ("SUGGEST_MODEL", "SUGGEST_THINKING"), "chat": ("CHAT_MODEL", "CHAT_THINKING")}
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]


class Unavailable(Exception):
    """Gemini can't be called here: no key, or no model set for this use."""


def available(use: str) -> bool:
    """Whether `use` can call Gemini, so a page can say so before anyone asks."""
    try:
        _settings(use)
        _client()
    except Unavailable:
        return False
    return True


def generate(
    use: str,
    contents: str | list,
    *,
    system: str | None = None,
    schema: dict | None = None,
    max_output_tokens: int | None = None,
    usage: dict | None = None,
) -> str:
    """One answer, whole. With `schema` (a JSON schema), the answer is JSON that follows it.
    Pass a dict as `usage` to get the call's model and token counts in it (see _log_usage)."""
    model, config = _config(use, system, schema, max_output_tokens)
    started = time.monotonic()
    response = _client().models.generate_content(model=model, contents=contents, config=config)
    _log_usage(use, model, response.usage_metadata, started, usage)
    return response.text or ""


def stream(
    use: str,
    contents: str | list,
    *,
    system: str | None = None,
    max_output_tokens: int | None = None,
    usage: dict | None = None,
) -> Iterator[str]:
    """The answer piece by piece, as Gemini writes it. The tokens are logged at the end, and put
    in `usage` if a dict is given. "The end" includes a reader who stops early (the chat's Stop
    closes the generator): the counts are then those Gemini reported up to that point."""
    model, config = _config(use, system, None, max_output_tokens)
    started = time.monotonic()
    last = None
    try:
        for chunk in _client().models.generate_content_stream(
            model=model, contents=contents, config=config
        ):
            last = chunk.usage_metadata or last
            if chunk.text:
                yield chunk.text
    finally:
        _log_usage(use, model, last, started, usage)


def _settings(use: str) -> tuple[str, str]:
    """The model and thinking level set for `use`."""
    model_var, thinking_var = USES[use]
    model = os.environ.get(model_var)
    if not model:
        raise Unavailable(f"{model_var} not set (see .env.example)")
    return model, os.environ.get(thinking_var, "low")


def _config(use, system, schema, max_output_tokens) -> tuple[str, types.GenerateContentConfig]:
    model, thinking = _settings(use)
    config = types.GenerateContentConfig(
        system_instruction=system,
        max_output_tokens=max_output_tokens,
        thinking_config=types.ThinkingConfig(thinking_level=thinking),
    )
    if schema is not None:
        config.response_mime_type = "application/json"
        config.response_json_schema = schema
    return model, config


@functools.cache
def _client() -> genai.Client:
    """A Vertex AI client: the key file if there is one, else the service's own account on Cloud
    Run (K_SERVICE is set there). Made once, then reused."""
    if Path(KEY_FILE).exists():
        credentials = service_account.Credentials.from_service_account_file(KEY_FILE, scopes=SCOPES)
        project = credentials.project_id
    elif os.environ.get("K_SERVICE"):
        credentials, project = google.auth.default(scopes=SCOPES)
    else:
        raise Unavailable(f"no key at {KEY_FILE}")
    return genai.Client(
        vertexai=True,
        project=project,
        location=os.environ.get("LLM_LOCATION", "us"),
        credentials=credentials,
        # Retries rate limits (429) and server errors; 2 min per call at most.
        http_options=types.HttpOptions(
            timeout=120_000, retry_options=types.HttpRetryOptions(attempts=3)
        ),
    )


def _log_usage(use: str, model: str, metadata, started: float, into: dict | None) -> None:
    """Token counts for cost tracking (thinking is billed as output). Never the prompt or answer.
    Also copied into `into`, for callers that store them (the chat, per answer).

    Vertex reports the counts only with a stream's last piece. A stream stopped before it has
    none, though its input was billed: the counts are then None ("unknown"), not 0."""
    seconds = round(time.monotonic() - started, 2)
    if metadata is None:
        counts = dict.fromkeys(("input", "cached", "output", "thinking"))
        log.info(
            "gemini %s %s: stopped before Gemini reported its tokens, %.1f s", use, model, seconds
        )
    else:
        counts = {
            "input": metadata.prompt_token_count or 0,
            "cached": metadata.cached_content_token_count or 0,
            "output": metadata.candidates_token_count or 0,
            "thinking": metadata.thoughts_token_count or 0,
        }
        log.info(
            "gemini %s %s: %d input tokens (%d cached), %d output + %d thinking, %.1f s",
            use,
            model,
            *counts.values(),
            seconds,
        )
    if into is not None:
        into.update(model=model, seconds=seconds, **counts)
