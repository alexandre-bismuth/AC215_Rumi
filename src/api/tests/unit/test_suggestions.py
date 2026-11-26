"""Suggested topics and the summary of a user's sources (sources.py), with Gemini stubbed."""

import json

import llm
import pytest
import sources

SHARED = [
    {"id": 1, "kind": "description", "title": "Description", "text": "I build RAG systems."},
    {"id": 2, "kind": "pdf", "title": "cv.pdf", "text": "Dense retrieval at Anthropic."},
]


def test_the_fallback_finds_names_and_aliases_most_mentioned_first_labs_last():
    text = "Dense retrieval, more dense retrieval. RAG with LoRA. We use NVIDIA GPUs at Anthropic."
    # Ties keep the catalog's order.
    assert sources.keyword_topics(text) == [
        "retrieval-and-embeddings", "retrieval-augmented-generation", "fine-tuning", "anthropic",
        "nvidia",
    ]  # fmt: skip


def test_acronyms_match_only_in_capitals_and_whole_words():
    assert sources.keyword_topics("a rag doll, drag and dropped") == []
    assert sources.keyword_topics("RAG-based") == []  # part of a longer word
    assert "retrieval-augmented-generation" in sources.keyword_topics("We use RAG.")


def test_a_licence_line_suggests_no_lab():
    assert sources.keyword_topics("Released under the MIT License.") == []


def test_labs_are_capped():
    found = sources.keyword_topics("OpenAI, Anthropic, NVIDIA, Google DeepMind", labs=2)
    assert found == ["google-deepmind", "openai"]  # "DeepMind" is also an alias: two mentions


def test_gemini_answer_keeps_only_catalog_ids_and_one_line(monkeypatch):
    calls = []

    def generate(use, contents, **kwargs):
        calls.append((use, contents, kwargs))
        return json.dumps({"summary": "I work on\nretrieval.", "topics": [
            "retrieval-and-embeddings", "made-up-topic", "anthropic", "retrieval-and-embeddings"]})  # fmt: skip

    monkeypatch.setattr(llm, "generate", generate)
    summary, suggested = sources.ask_gemini(SHARED)
    assert summary == "I work on retrieval."
    assert suggested == ["retrieval-and-embeddings", "anthropic"]
    use, prompt, kwargs = calls[0]
    assert use == "suggest" and kwargs["schema"] == sources.SCHEMA_OUT
    assert '<pdf title="cv.pdf">\nDense retrieval at Anthropic.\n</pdf>' in prompt
    assert "cs.CL: Computation and language" in prompt  # the catalog it picks from


class FakeConn:
    """Just enough of a connection for refresh(): the stored row, and the last one written."""

    def __init__(self, stored=None):
        self.stored, self.written = stored, None

    def execute(self, sql, params=None):
        if sql.lstrip().startswith("INSERT"):
            self.written = params
        return self

    def fetchone(self):
        return self.stored


@pytest.fixture
def shared(monkeypatch):
    monkeypatch.setattr(sources, "texts", lambda conn, user_id: [dict(s) for s in SHARED])
    monkeypatch.setattr(sources, "summary", lambda conn, user_id: conn.stored)
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-test")


def test_without_gemini_the_keywords_suggest_and_there_is_no_summary(monkeypatch, shared):
    monkeypatch.setattr(llm, "available", lambda use: False)
    conn = FakeConn()
    row = sources.refresh(conn, "uid-1")
    assert row["summary"] == "" and row["model"] is None
    assert row["suggested"] == ["retrieval-augmented-generation", "retrieval-and-embeddings",
                                "anthropic"]  # fmt: skip
    assert conn.written == row


def test_when_gemini_fails_the_keywords_suggest(monkeypatch, shared, caplog):
    monkeypatch.setattr(llm, "available", lambda use: True)

    def broken(*args, **kwargs):
        raise TimeoutError("Gemini took too long")

    monkeypatch.setattr(llm, "generate", broken)
    row = sources.refresh(FakeConn(), "uid-1")
    assert row["model"] is None and row["suggested"]
    assert "fell back to keywords: TimeoutError" in caplog.text
    assert "RAG" not in caplog.text  # never the user's text


def test_gemini_is_asked_again_only_when_something_changed(monkeypatch, shared):
    monkeypatch.setattr(llm, "available", lambda use: True)
    asked = []
    monkeypatch.setattr(sources, "ask_gemini", lambda s: asked.append(1) or ("I study RAG.", []))
    made_from = sources.fingerprint(SHARED)
    current = {"made_from": made_from, "summary": "x", "suggested": [], "model": "gemini-test"}
    assert sources.refresh(FakeConn(current), "uid-1") == current
    assert asked == []
    # The same sources, but last time Gemini was down: ask it now.
    sources.refresh(FakeConn(current | {"model": None}), "uid-1")
    assert asked == [1]


def test_the_fingerprint_changes_with_any_text():
    changed = [SHARED[0], SHARED[1] | {"text": "Sparse retrieval."}]
    assert sources.fingerprint(SHARED) != sources.fingerprint(changed)
    assert sources.fingerprint(SHARED) == sources.fingerprint([dict(s) for s in SHARED])
