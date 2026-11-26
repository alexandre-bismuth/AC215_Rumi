import json

import pandas as pd
import profiles
import pytest
from google.genai import types
from profiles import prompt_for, write_profiles


def reply(text, prompt_tokens=1000, output_tokens=40):
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=prompt_tokens, candidates_token_count=output_tokens
        ),
    )


class FakeGemini:
    """Answers every request with the same profile; records the prompts."""

    def __init__(self, text=" I work on retrieval. "):
        self.text = text
        self.prompts = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        return reply(self.text)


PAPERS = {
    f"p{i}": {"arxiv_id": f"p{i}", "title": f"Title {i}", "abstract": f"Abstract {i}."}
    for i in range(4)
}
PROFILE_PAPERS = pd.DataFrame(
    {"user_id": ["u1", "u1", "u2", "u2"], "arxiv_id": ["p0", "p1", "p2", "p3"]}
)


def test_the_prompt_lists_each_paper_in_order_with_the_app_example():
    prompt = prompt_for([PAPERS["p1"], PAPERS["p0"]])
    assert "1. Title 1\nAbstract 1." in prompt
    assert prompt.index("Title 1") < prompt.index("Title 0")
    assert "Research focus & methodology" in prompt
    assert "Don't copy a paper title" in prompt


def test_one_call_per_user_then_the_cache(tmp_path):
    cache = tmp_path / "profiles.jsonl"
    gemini = FakeGemini()
    texts, stats = write_profiles(PROFILE_PAPERS, PAPERS, cache, gemini)
    assert texts == {"u1": "I work on retrieval.", "u2": "I work on retrieval."}
    assert len(gemini.prompts) == 2 and "Title 2" in gemini.prompts[1]
    # 2 × (1,000 input + 40 output tokens) at $0.30 and $2.50 per million
    assert stats["cost_usd_this_run"] == pytest.approx(0.0008)

    again = FakeGemini()
    texts_again, stats_again = write_profiles(PROFILE_PAPERS, PAPERS, cache, again)
    assert again.prompts == [] and texts_again == texts
    assert stats_again["from_cache"] == 2 and stats_again["cost_usd_this_run"] == 0
    assert stats_again["cost_usd_all_profiles"] == pytest.approx(0.0008)


def test_without_a_client_the_cache_must_hold_every_profile(tmp_path):
    cache = tmp_path / "profiles.jsonl"
    write_profiles(PROFILE_PAPERS, PAPERS, cache, FakeGemini())
    cache.chmod(0o444)  # read-only: opening it for writing would fail
    texts, stats = write_profiles(PROFILE_PAPERS, PAPERS, cache, None)
    assert texts == {"u1": "I work on retrieval.", "u2": "I work on retrieval."}
    assert stats["written"] == 0
    one_more = pd.concat([PROFILE_PAPERS, pd.DataFrame({"user_id": ["u3"], "arxiv_id": ["p0"]})])
    with pytest.raises(SystemExit, match="1 profiles aren't in the cache"):
        write_profiles(one_more, PAPERS, cache, None)


def test_a_new_prompt_version_writes_the_profiles_again(tmp_path, monkeypatch):
    cache = tmp_path / "profiles.jsonl"
    write_profiles(PROFILE_PAPERS, PAPERS, cache, FakeGemini())
    monkeypatch.setattr(profiles, "PROMPT_VERSION", "v2")
    gemini = FakeGemini("I study ranking.")
    texts, _ = write_profiles(PROFILE_PAPERS, PAPERS, cache, gemini)
    assert len(gemini.prompts) == 2 and texts["u1"] == "I study ranking."
    versions = [json.loads(line)["prompt_version"] for line in cache.read_text().splitlines()]
    assert versions == ["v1", "v1", "v2", "v2"]


def test_an_empty_profile_stops_the_run(tmp_path):
    with pytest.raises(RuntimeError, match="empty profile"):
        write_profiles(PROFILE_PAPERS, PAPERS, tmp_path / "profiles.jsonl", FakeGemini("  "))


def test_the_budget_stops_the_run(tmp_path, monkeypatch):
    monkeypatch.setattr(profiles, "BUDGET_USD", 0.0003)  # one profile costs $0.0004
    cache = tmp_path / "profiles.jsonl"
    with pytest.raises(SystemExit, match="budget"):
        write_profiles(PROFILE_PAPERS, PAPERS, cache, FakeGemini())
    assert len(cache.read_text().splitlines()) == 1  # stopped before the second profile


def test_other_papers_for_a_user_write_the_profile_again(tmp_path):
    # e.g. a new cutoff or profile size: the cached text describes papers the user no longer has.
    cache = tmp_path / "profiles.jsonl"
    write_profiles(PROFILE_PAPERS, PAPERS, cache, FakeGemini())
    moved = PROFILE_PAPERS.replace({"arxiv_id": {"p1": "p3"}})  # u1's papers change, u2's don't
    gemini = FakeGemini("I study ranking.")
    texts, stats = write_profiles(moved, PAPERS, cache, gemini)
    assert len(gemini.prompts) == 1 and texts["u1"] == "I study ranking."
    assert stats["from_cache"] == 1


def test_profiles_cached_before_their_papers_were_listed(tmp_path, monkeypatch):
    cache = tmp_path / "profiles.jsonl"
    write_profiles(PROFILE_PAPERS, PAPERS, cache, FakeGemini())
    records = [json.loads(line) for line in cache.read_text().splitlines()]
    for record in records:
        del record["papers"]  # as written before 11/26
    cache.write_text("".join(json.dumps(r) + "\n" for r in records))
    # Written with ADR 0024's split, the one splits.py still has: still used.
    assert write_profiles(PROFILE_PAPERS, PAPERS, cache, None)[1]["from_cache"] == 2
    # With another profile size they may describe other papers: written again.
    monkeypatch.setattr(profiles, "PROFILE_SIZE", 10)
    with pytest.raises(SystemExit, match="2 profiles aren't in the cache"):
        write_profiles(PROFILE_PAPERS, PAPERS, cache, None)
