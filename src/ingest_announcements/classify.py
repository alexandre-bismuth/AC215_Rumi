"""What a post is, asked of Gemini Flash-Lite after the rules: the posts the rules keep.

The rules can't see what a feed doesn't mark: a lab's customer stories filed with its research,
an event recap with no "recap" in its title. The model reads only the post's title and the
lab's own summary from its feed (never the page, never anything else), and answers one type.
Only release, research and policy are announcements; the type is stored with the item.

Credentials: the key file at LLM_KEY_FILE (on a laptop, ../secrets mounted at /secrets), else the
account the job runs as (Cloud Run), which needs the Vertex AI User role.
"""

import hashlib
import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger("ingest_announcements")

MODEL = "gemini-3.5-flash-lite"
LOCATION = os.environ.get("LLM_LOCATION", "us")
KEY_FILE = os.environ.get("LLM_KEY_FILE", "/secrets/llm-service-account.json")
SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]

ANNOUNCEMENT_TYPES = ("release", "research", "policy")
TYPES = [*ANNOUNCEMENT_TYPES, "customer_story", "partnership", "interview", "event", "people",
         "guide", "other"]  # fmt: skip
SCHEMA = {"type": "object", "properties": {"type": {"type": "string", "enum": TYPES}},
          "required": ["type"]}  # fmt: skip

PROMPT = """You sort the posts of AI labs' blogs for a daily digest of research news. You get a
post's title and, when the lab gives one, its own one-line summary. Answer the post's type:
- release: a model, product, feature, dataset, benchmark or tool made available, or a price or
  access change to one.
- research: a result, paper, method, study, report or technical deep dive by the lab itself.
- policy: a position, a safety, security or governance statement, framework or disclosure.
- customer_story: how a company, a public body, a team or a person uses the lab's models,
  products or tools, including scientists using a lab's tool in their own work.
- partnership: a partnership, collaboration, deal, alliance, investment, acquisition, or a
  program with another organisation or a government.
- interview: an interview, a podcast, a conversation or a keynote.
- event: an event, conference, summit or workshop, or a recap of one.
- people: hires, appointments, boards, awards, funding rounds, offices, company news.
- guide: a tutorial, how-to, course or guide.
- other: anything else (a newsletter, a roundup, an opinion without a position, marketing).
When a partner is named but the post mainly makes something new available, it is a release;
when it mainly announces the relationship or a customer's results, it is not."""


def prompt_id(prompt: str = PROMPT) -> str:
    """What the saved answers are tied to: a new model, prompt or schema asks again."""
    return hashlib.sha256(f"{MODEL}\n{prompt}\n{json.dumps(SCHEMA)}".encode()).hexdigest()[:12]


PROMPT_ID = prompt_id()


class Unavailable(RuntimeError):
    """Gemini could not be asked (no credentials) or did not answer (an error after the
    client's 3 tries): the lab fails for the day and writes nothing, so a loaded day stays."""


class NoAnswer(Unavailable):
    """Gemini answered this post, but not with a type: a refusal, an empty or malformed answer.
    If other posts of the run were typed, the post is left out as "other" and its lab is written;
    if none were, Gemini is taken to be down (Unavailable)."""


class Classifier:
    def __init__(self, client=None):
        self.client = client  # a fake one in tests; made on the first call otherwise
        self.calls = 0
        self.failures = 0  # calls that failed after the client's retries, or answered oddly
        self.tokens = {"input": 0, "output": 0, "thinking": 0}
        self.seconds = 0.0

    def _make_client(self):
        try:
            import google.auth
            from google import genai
            from google.genai import types
            from google.oauth2 import service_account

            if Path(KEY_FILE).exists():
                credentials = service_account.Credentials.from_service_account_file(
                    KEY_FILE, scopes=SCOPES
                )
                project = credentials.project_id
            else:
                credentials, project = google.auth.default(scopes=SCOPES)
            return genai.Client(
                vertexai=True, project=project, location=LOCATION, credentials=credentials,
                http_options=types.HttpOptions(  # rate limits and server errors: 3 tries
                    timeout=60_000, retry_options=types.HttpRetryOptions(attempts=3)),
            )  # fmt: skip
        except Exception as error:  # no key, no account: never the key's content in the log
            raise Unavailable(f"no Gemini credentials: {type(error).__name__}") from error

    def type_of(self, title: str, summary: str) -> str:
        """The post's type, one of TYPES. Raises Unavailable (or NoAnswer, its kind)."""
        from google.genai import types

        self.client = self.client or self._make_client()
        text = f"Title: {title}\nSummary: {summary or '(none)'}"
        started = time.monotonic()
        try:
            response = self.client.models.generate_content(
                model=MODEL,
                contents=text,
                config=types.GenerateContentConfig(
                    system_instruction=PROMPT,
                    response_mime_type="application/json",
                    response_json_schema=SCHEMA,
                    thinking_config=types.ThinkingConfig(thinking_level="minimal"),
                    max_output_tokens=64,
                ),
            )
        except Exception as error:
            self.failures += 1
            raise Unavailable(f"Gemini failed: {type(error).__name__}") from error
        try:
            answer = json.loads(response.text or "")["type"]
        except (ValueError, TypeError, KeyError) as error:
            self.failures += 1
            raise NoAnswer(f"no type in Gemini's answer: {type(error).__name__}") from error
        if answer not in TYPES:
            self.failures += 1
            raise NoAnswer(f"Gemini answered an unknown type: {answer!r}")
        self.calls += 1
        self.seconds += time.monotonic() - started
        usage = response.usage_metadata
        if usage:
            self.tokens["input"] += usage.prompt_token_count or 0
            self.tokens["output"] += usage.candidates_token_count or 0
            self.tokens["thinking"] += usage.thoughts_token_count or 0
        return answer
