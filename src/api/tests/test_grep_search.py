"""Tests for grep_search with a fake Gemini and a fake database (run: uv run pytest)."""

import context_search
import grep_search as gs
import pytest
from google.genai import types

PAPERS = [
    {"item_id": "a", "title": "Long-context retrieval", "abstract": "We study long\ncontexts."},
    {"item_id": "b", "title": "Dense retrievers", "abstract": "Embeddings for RAG."},
    {"item_id": "c", "title": "Speech", "abstract": "Audio models."},
]


class FakeConnection:
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        assert sql == context_search.CATALOG_SQL
        return PAPERS


def turn(*calls):
    parts = [
        types.Part(function_call=types.FunctionCall(id=f"call_{i}", name=name, args=args))
        for i, (name, args) in enumerate(calls)
    ]
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=1000, cached_content_token_count=0,
            candidates_token_count=10, thoughts_token_count=5,
        ),
    )  # fmt: skip


def submit(*ids):
    return ("submit_results", {"results": [{"paper_id": i, "reason": "r"} for i in ids]})


class FakeGemini:
    def __init__(self, turns):
        self.turns = list(turns)
        self.requests = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.requests.append({"contents": list(contents), "config": config})
        return self.turns.pop(0) if self.turns else turn(submit())


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-test")
    monkeypatch.setenv("LLM_THINKING", "low")
    monkeypatch.setattr(context_search, "connect", FakeConnection)


def run(monkeypatch, *turns, limit=5):
    gemini = FakeGemini(turns)
    monkeypatch.setattr(context_search, "gemini", lambda: gemini)
    return gs.grep_search("long contexts", limit), gemini


def searcher():
    return gs.Searcher({p["item_id"]: p for p in PAPERS})


def test_grep_is_case_insensitive_over_title_and_abstract_and_shows_the_match():
    text, note = searcher().grep(r"long[- ]context|rag\b")
    assert note == "2 papers match"
    assert "[a] Long-context retrieval\n    Long-context retrieval. We study long contexts." in text
    assert "[b] Dense retrievers" in text and "[c]" not in text


def test_grep_lists_at_most_max_matches_and_says_how_many_more(monkeypatch):
    monkeypatch.setattr(gs, "MAX_MATCHES", 1)
    text, _ = searcher().grep(".")
    assert text.count("[") == 1 and "(2 more papers match" in text


def test_the_model_sees_only_a_window_around_a_match(monkeypatch):
    monkeypatch.setattr(gs, "CONTEXT", 3)
    text, _ = searcher().grep("study")
    assert text.endswith("…We study lo…")


def test_tools_refuse_bad_calls_with_a_message(monkeypatch):
    s = searcher()
    for call, message in [
        (lambda: s.grep("("), "invalid pattern"),
        (lambda: s.grep("x" * (gs.MAX_PATTERN + 1)), "longer than"),
        (lambda: s.grep("(a+)+b"), "nested quantifiers"),
        (lambda: s.read(["zzz"]), "unknown paper ids: zzz"),
        (lambda: s.read(["a"] * (gs.READ_AT_ONCE + 1)), "at most"),
    ]:
        with pytest.raises(ValueError, match=message):
            call()
    monkeypatch.setattr(gs, "MAX_READS", 1)
    s.read(["a"])
    s.read(["a"])  # rereading costs nothing
    with pytest.raises(ValueError, match="limit reached"):
        s.read(["b"])


def test_a_full_search_greps_reads_and_returns_known_ids_best_first(monkeypatch):
    answer, gemini = run(
        monkeypatch,
        turn(("grep", {"pattern": "context"}), ("grep", {"pattern": "("})),
        turn(("read", {"paper_ids": ["a", "b"]})),
        turn(submit("b", "zzz", "a", "b")),
    )
    assert answer.results == ["b", "a"]  # unknown and repeated ids dropped
    assert [(s.turn, s.tool) for s in answer.trace] == [
        (1, "grep"), (1, "grep"), (2, "read"), (3, "submit_results"),
    ]  # fmt: skip
    assert (answer.turns, answer.greps, answer.papers_read) == (3, 1, 2)
    assert (answer.input_tokens, answer.output_tokens, answer.thinking_tokens) == (3000, 30, 15)

    # The model is told how many papers there are, not what they are.
    instruction = gemini.requests[0]["config"].system_instruction
    assert "today's 3 new papers" in instruction and "Long-context" not in instruction
    responses = [p.function_response for p in gemini.requests[1]["contents"][2].parts]
    assert "[a] Long-context retrieval" in responses[0].response["content"]
    assert responses[1].response["error"].startswith("invalid pattern")


def test_the_limit_caps_the_results_and_the_last_turn_may_only_submit(monkeypatch):
    answer, _ = run(monkeypatch, turn(submit("a", "b")), limit=1)
    assert answer.results == ["a"]

    grepping = turn(("grep", {"pattern": "x"}))
    answer, gemini = run(monkeypatch, *[grepping] * gs.MAX_TURNS)
    assert answer.turns == gs.MAX_TURNS
    last = gemini.requests[-1]["config"].tool_config.function_calling_config
    assert last.allowed_function_names == ["submit_results"]
