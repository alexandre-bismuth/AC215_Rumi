"""Every Gemini call of the app's features goes through here (ADR 0050).

Two uses, each with its own model and thinking level in the environment:
- "suggest": headlines, summaries, suggested topics and questions (SUGGEST_MODEL, SUGGEST_THINKING);
- "chat": the paper chat (CHAT_MODEL, CHAT_THINKING).

On a laptop the key is ../secrets/llm-service-account.json (mounted at /secrets); on Cloud Run, the
service's own account. Without either, or without a model set, `Unavailable` is raised and the
caller falls back (a fresh clone and CI have no key). Each call logs its tokens, never the text.

Gemini is invite-only (invites.py): every call names the user whose request makes it, is refused
with `NotAllowed` unless they are approved with credit left, holds its most against their credit
while it runs, and is then charged to them at list price (PRICES); a call that fails before any
answer is charged nothing, as Vertex bills none. `NotAllowed` is an `Unavailable`, so every
caller's fallback applies to it too. What every reader shares (a paper's headline and summary) is
charged to the platform instead of a user: `invites.PLATFORM`, with a limit per day.
"""

import functools
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path

import google.auth
import invites
import psycopg
import search
from google import genai
from google.genai import types
from google.oauth2 import service_account

log = logging.getLogger(__name__)

KEY_FILE = os.environ.get("LLM_KEY_FILE", "/secrets/llm-service-account.json")
USES = {"suggest": ("SUGGEST_MODEL", "SUGGEST_THINKING"), "chat": ("CHAT_MODEL", "CHAT_THINKING")}
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
# List prices in dollars per 1M tokens, (input, output), read 2026-11-23 (ADR 0050). Thinking is
# billed as output. Cached input is charged in full: a little more than Vertex bills, never less.
# A model not listed is charged at the highest price.
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-4-hydrogen": (1.50, 7.50),
    "gemini-4-neon": (3.00, 15.00),
}
CHARS_PER_TOKEN = 4  # to guess token counts from characters (a call's most, a stopped stream)
RESERVE_OUTPUT = 8_192  # output tokens held for a call that sets no max_output_tokens
# Thinking charged for a stream stopped before Gemini reported its counts: thinking comes first and
# isn't seen, so a stop would otherwise make it free. About what one answer thinks at level "low".
STOPPED_THINKING = 1_000


class Unavailable(Exception):
    """Gemini can't be called here: no key, or no model set for this use."""


class NotAllowed(Unavailable):
    """This user may not use Gemini: `state` is invites.State ("none", "requested", "declined",
    or "used_up" once their credit is spent)."""

    def __init__(self, state: str):
        super().__init__(f"Gemini is not on for this user ({state})")
        self.state = state


def available(use: str, user_id: str | None = None) -> bool:
    """Whether `use` can call Gemini, for this user if one is given, so a page can say so before
    anyone asks. The key and model are checked first: without them no database is needed."""
    try:
        _settings(use)
        _client()
        if user_id is not None:
            _check(user_id)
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
    user_id: str,
) -> str:
    """One answer, whole, for `user_id` (see the module's docstring). With `schema` (a JSON
    schema), the answer is JSON that follows it. Pass a dict as `usage` to get the call's model
    and token counts in it (see _log_usage)."""
    model, config = _config(use, system, schema, max_output_tokens)
    client = _client()
    sent = len(system or "") + len(str(contents))
    spend = _reserve(user_id, use, model, sent, max_output_tokens)
    started = time.monotonic()
    try:
        response = client.models.generate_content(model=model, contents=contents, config=config)
    except BaseException:
        _cancel(spend)  # refused or failed: Vertex bills nothing
        raise
    _log_usage(use, model, response.usage_metadata, started, usage, spend)
    return response.text or ""


def stream(
    use: str,
    contents: str | list,
    *,
    system: str | None = None,
    max_output_tokens: int | None = None,
    usage: dict | None = None,
    user_id: str,
) -> Iterator[str]:
    """The answer piece by piece, as Gemini writes it, for `user_id`. Checked at once (a read, so
    call it off the event loop); the credit is held when the first piece is asked for, so a
    stream never read holds nothing. The tokens are logged at the end, and put in `usage` if a
    dict is given. "The end" includes a reader who stops early (the chat's Stop closes the
    generator): the counts are then those Gemini reported up to that point. A stream that fails
    before its first piece is charged nothing."""
    model, config = _config(use, system, None, max_output_tokens)
    client = _client()
    _check(user_id)
    sent = len(system or "") + len(str(contents))

    def pieces():
        spend = _reserve(user_id, use, model, sent, max_output_tokens)
        started, last, written, answered = time.monotonic(), None, 0, False
        try:
            for chunk in client.models.generate_content_stream(
                model=model, contents=contents, config=config
            ):
                answered = True
                last = chunk.usage_metadata or last
                if chunk.text:
                    written += len(chunk.text)
                    yield chunk.text
        finally:
            if answered:
                _log_usage(use, model, last, started, usage, spend, guess=(sent, written))
            else:
                _cancel(spend)

    return pieces()


def _check(user_id: str) -> None:
    """Refuse the call unless the user is approved with credit left (invites.py). A read only:
    `_reserve` checks again as it holds the credit."""
    state = invites.access(user_id).state
    if state != "on":
        raise NotAllowed(state)


def _reserve(user_id: str, use: str, model: str, sent: int, max_output_tokens: int | None) -> int:
    """Hold the call's most against the user's credit, or refuse it; returns the spend row. The
    most: the characters sent as tokens, and every output token allowed."""
    output = max_output_tokens or RESERVE_OUTPUT
    most = cost(model, {"input": sent // CHARS_PER_TOKEN, "output": output, "thinking": 0})
    state, spend = invites.reserve(user_id, use, model, most)
    if spend is None:
        raise NotAllowed(state)
    return spend


def _cancel(spend: int) -> None:
    """Drop what a call held, as it was billed nothing."""
    try:
        invites.cancel(spend)
    except (search.Unavailable, psycopg.Error) as error:  # it then stays charged at its most
        log.error("gemini hold not released: %s", type(error).__name__)


def cost(model: str, counts: dict) -> float:
    """A call's price in dollars: input at the input price, output and thinking at the output's."""
    if model not in PRICES:
        log.warning("no price for %s: charged at the highest", model)
    per_input, per_output = PRICES.get(model, max(PRICES.values()))
    return (
        counts["input"] * per_input + (counts["output"] + counts["thinking"]) * per_output
    ) / 1e6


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


def _log_usage(use: str, model: str, metadata, started: float, into: dict | None, spend: int,
               guess: tuple[int, int] = (0, 0)) -> None:  # fmt: skip
    """Token counts for cost tracking (thinking is billed as output). Never the prompt or answer.
    Also copied into `into`, for callers that store them (the chat, per answer), and charged to
    the user on their spend row (`spend`).

    Vertex reports the counts only with a stream's last piece. A stream stopped before it has
    none, though its input was billed: the counts are then None ("unknown"), not 0, and the
    charge is guessed from `guess`, the characters sent and written, plus STOPPED_THINKING."""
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
    estimated = metadata is None
    if estimated:
        sent, written = guess
        counts = {"input": sent // CHARS_PER_TOKEN, "output": written // CHARS_PER_TOKEN,
                  "thinking": STOPPED_THINKING}  # fmt: skip
    try:
        invites.settle(spend, counts, cost(model, counts), estimated)
    except (search.Unavailable, psycopg.Error) as error:  # the answer is kept all the same
        # The row keeps what was held: the call's most.
        log.error("gemini %s call not settled: %s", use, type(error).__name__)
