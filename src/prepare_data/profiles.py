"""A research-interest profile per user, written by Gemini from the papers the split chose for
it. It imitates what an app user types at onboarding, where the app asks
for "Research focus & methodology" (src/frontend/app/page.js), so that training, evaluation and
the app all see the same kind of text.

Cached in profiles.jsonl by (user, model, prompt version, papers): a rerun pays only for the
users it hasn't written yet, and the snapshot can be rebuilt with the same text, since Gemini's
output can change from one call to the next. Change PROMPT_VERSION whenever the prompt changes;
a change to the split that picks other papers for a user writes that profile again.
"""

import json
import logging
from pathlib import Path

import pandas as pd
from google import genai
from google.genai import types
from google.oauth2 import service_account
from splits import CUTOFF, EVAL_MIN_UP, PROFILE_SIZE

log = logging.getLogger(__name__)

MODEL = "gemini-3.5-flash-lite"  # cheap enough for thousands of profiles (~$0.0013 each)
LOCATION = "us"  # Gemini isn't served in us-east4
PROMPT_VERSION = "v1"
TEMPERATURE = 0  # the steadiest output; the cache, not this, makes a snapshot rebuildable
PRICE_PER_M = {"input": 0.30, "output": 2.50}  # USD per 1M tokens
BUDGET_USD = 25.0  # all profiles together, the team's cap: stop and ask before going over
# Profiles cached before 11/26 don't list their papers. All were written with ADR 0024's split
# (cutoff, 👍 needed by an evaluation user, papers per profile), so they count only with it.
LEGACY_SPLIT = ("2024-09-01", 10, 15)

PROMPT = """A researcher liked the papers below, oldest first. Write what they would type when \
a paper recommender asks for their "Research focus & methodology", like this example:
"I work on contrastive learning for scientific document retrieval, mostly embedding models and \
evaluation on small labelled datasets."

Rules:
- First person, one to three sentences, at most 60 words.
- Their topics and methods in general terms: name fields, problems and techniques, not single papers.
- Don't copy a paper title, and don't mention authors, venues or these papers.
- Only the text they would type, nothing else.

Papers:
{papers}"""


def gemini_client(key_file: str) -> genai.Client:
    """A Vertex AI client with the LLM key, as in src/api/context_search.py."""
    credentials = service_account.Credentials.from_service_account_file(
        key_file, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return genai.Client(
        vertexai=True,
        project=credentials.project_id,
        location=LOCATION,
        credentials=credentials,
        # Retries rate limits (429) and server errors; 2 min per call at most.
        http_options=types.HttpOptions(
            timeout=120_000, retry_options=types.HttpRetryOptions(attempts=3)
        ),
    )


def prompt_for(papers: list[dict]) -> str:
    listed = "\n\n".join(
        f"{n}. {p['title']}\n{p['abstract']}" for n, p in enumerate(papers, start=1)
    )
    return PROMPT.format(papers=listed)


def cost_usd(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * PRICE_PER_M["input"] + output_tokens * PRICE_PER_M["output"]) / 1e6


def read_cache(cache: Path) -> list[dict]:
    if not cache.exists():
        return []
    return [json.loads(line) for line in cache.read_text().splitlines() if line]


def write_profiles(
    profile_papers: pd.DataFrame, papers: dict[str, dict], cache: Path, client
) -> tuple[dict[str, str], dict]:
    """({user_id: profile_text}, counts and cost) for every user in profile_papers.

    profile_papers: split()'s profiles (user_id, arxiv_id, in time order within each user);
    papers: fetch_metadata()'s titles and abstracts;
    client: gemini_client(), or None (no key, as on Vertex): the cache must hold every profile.
    """
    records = read_cache(cache)
    spent = sum(cost_usd(r["input_tokens"], r["output_tokens"]) for r in records)
    by_user = profile_papers.groupby("user_id", sort=True)["arxiv_id"].apply(list)
    legacy = (CUTOFF.date().isoformat(), EVAL_MIN_UP, PROFILE_SIZE) == LEGACY_SPLIT
    # A cached profile counts if this model and prompt wrote it from the papers this run picked.
    done = {
        r["user_id"]: r
        for r in records
        if r["user_id"] in by_user.index
        and (r["model"], r["prompt_version"]) == (MODEL, PROMPT_VERSION)
        and r.get("papers", by_user[r["user_id"]] if legacy else None) == by_user[r["user_id"]]
    }
    todo = [u for u in by_user.index if u not in done]
    log.info(
        "%d profiles: %d cached, %d to write ($%.2f spent so far)",
        len(by_user),
        len(by_user) - len(todo),
        len(todo),
        spent,
    )

    if todo and client is None:
        raise SystemExit(
            f"{len(todo)} profiles aren't in the cache {cache}: run this step with LLM_KEY_FILE "
            "pointing to the Gemini key to write them, then upload the cache"
        )
    tokens = {"input": 0, "output": 0}
    if todo:  # the cache is opened for writing only when there's something to add
        cache.parent.mkdir(parents=True, exist_ok=True)
        with cache.open("a") as f:
            for n, user_id in enumerate(todo, start=1):
                # Checked before each call, so the budget can be passed by one profile (~$0.002).
                if spent >= BUDGET_USD:
                    raise SystemExit(
                        f"Profiles have cost ${spent:.2f}: over the ${BUDGET_USD:.0f} budget, "
                        "ask first."
                    )
                prompt = prompt_for([papers[i] for i in by_user[user_id]])
                config = types.GenerateContentConfig(
                    temperature=TEMPERATURE,
                    # No tools here; also stops a log line per call about automatic function
                    # calling.
                    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                )
                response = client.models.generate_content(
                    model=MODEL, contents=prompt, config=config
                )
                text = (response.text or "").strip()
                if not text:
                    raise RuntimeError(f"Gemini wrote an empty profile for user {user_id}")
                usage = response.usage_metadata
                record = {
                    "user_id": user_id,
                    "model": MODEL,
                    "prompt_version": PROMPT_VERSION,
                    "papers": by_user[user_id],
                    "profile_text": text,
                    "input_tokens": usage.prompt_token_count or 0,
                    # Thinking tokens, if any, are billed as output.
                    "output_tokens": (usage.candidates_token_count or 0)
                    + (usage.thoughts_token_count or 0),
                }
                f.write(json.dumps(record) + "\n")
                f.flush()  # an interrupted run keeps every profile it paid for
                done[user_id] = record
                tokens["input"] += record["input_tokens"]
                tokens["output"] += record["output_tokens"]
                spent += cost_usd(record["input_tokens"], record["output_tokens"])
                if n % 50 == 0:
                    log.info("wrote %d of %d profiles", n, len(todo))

    stats = {
        "users": len(by_user),
        "from_cache": len(by_user) - len(todo),
        "written": len(todo),
        "input_tokens": tokens["input"],
        "output_tokens": tokens["output"],
        "cost_usd_this_run": round(cost_usd(tokens["input"], tokens["output"]), 4),
        "cost_usd_all_profiles": round(spent, 4),
    }
    return {u: done[u]["profile_text"] for u in by_user.index}, stats
