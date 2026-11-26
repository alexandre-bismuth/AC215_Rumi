"""llm.py: which model each use calls, the fallbacks without a key, and the token log."""

import logging
from types import SimpleNamespace

import llm
import pytest
from google.genai import types


class FakeModels:
    """Stands in for client.models: records each request and answers with fixed text."""

    def __init__(self):
        self.requests = []

    def generate_content(self, model, contents, config):
        self.requests.append({"model": model, "contents": contents, "config": config})
        return SimpleNamespace(text="An answer.", usage_metadata=usage())

    def generate_content_stream(self, model, contents, config):
        self.requests.append({"model": model, "contents": contents, "config": config})
        yield SimpleNamespace(text="An ", usage_metadata=None)
        yield SimpleNamespace(text="", usage_metadata=None)  # a chunk with no text
        yield SimpleNamespace(text="answer.", usage_metadata=usage())


def usage():
    return types.GenerateContentResponseUsageMetadata(
        prompt_token_count=120,
        cached_content_token_count=20,
        candidates_token_count=8,
        thoughts_token_count=30,
    )


@pytest.fixture
def fake(monkeypatch):
    models = FakeModels()
    monkeypatch.setattr(llm, "_client", lambda: SimpleNamespace(models=models))
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-suggest")
    monkeypatch.setenv("SUGGEST_THINKING", "medium")
    monkeypatch.setenv("CHAT_MODEL", "gemini-chat")
    monkeypatch.delenv("CHAT_THINKING", raising=False)
    return models


def test_each_use_calls_its_own_model_and_thinking_level(fake):
    assert llm.generate("suggest", "Write a headline.") == "An answer."
    assert "".join(llm.stream("chat", "Explain it.")) == "An answer."
    suggest, chat = fake.requests
    assert suggest["model"] == "gemini-suggest"
    assert suggest["config"].thinking_config.thinking_level == "MEDIUM"
    assert chat["model"] == "gemini-chat"
    assert chat["config"].thinking_config.thinking_level == "LOW"  # the default


def test_a_schema_asks_for_json_and_a_system_text_is_passed(fake):
    schema = {"type": "object", "properties": {"headline": {"type": "string"}}}
    llm.generate("suggest", "Paper text", system="You write headlines.", schema=schema)
    config = fake.requests[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == schema
    assert config.system_instruction == "You write headlines."


def test_tokens_are_logged_but_never_the_text(fake, caplog):
    with caplog.at_level(logging.INFO, logger="llm"):
        llm.generate("suggest", "A private description")
        list(llm.stream("chat", "A private question"))
    assert "120 input tokens (20 cached), 8 output + 30 thinking" in caplog.text
    assert "private" not in caplog.text and "An answer" not in caplog.text


def test_the_caller_can_get_the_token_counts(fake):
    whole, streamed = {}, {}
    llm.generate("suggest", "Write a headline.", usage=whole)
    pieces = llm.stream("chat", "Explain it.", usage=streamed)
    assert next(pieces) == "An " and streamed == {}  # filled once the answer is complete
    list(pieces)
    for counts, model in ((whole, "gemini-suggest"), (streamed, "gemini-chat")):
        assert counts["model"] == model
        assert (counts["input"], counts["cached"], counts["output"], counts["thinking"]) == (
            120, 20, 8, 30,
        )  # fmt: skip
        assert counts["seconds"] >= 0


def test_a_stream_stopped_early_still_logs_its_tokens(fake, monkeypatch, caplog):
    def partial(model, contents, config):  # Gemini reports usage on the first piece already
        yield SimpleNamespace(text="An ", usage_metadata=usage())
        yield SimpleNamespace(text="answer.", usage_metadata=usage())

    monkeypatch.setattr(fake, "generate_content_stream", partial)
    counts = {}
    with caplog.at_level(logging.INFO, logger="llm"):
        pieces = llm.stream("chat", "Explain it.", usage=counts)
        assert next(pieces) == "An "
        pieces.close()  # the reader pressed Stop
    assert "gemini chat gemini-chat: 120 input tokens" in caplog.text
    assert counts["output"] == 8


def test_a_stream_stopped_before_any_count_says_unknown(fake, caplog):
    # As on Vertex: the counts come only with the last piece, and the reader stops before it.
    counts = {}
    with caplog.at_level(logging.INFO, logger="llm"):
        pieces = llm.stream("chat", "Explain it.", usage=counts)
        next(pieces)
        pieces.close()
    assert "stopped before Gemini reported its tokens" in caplog.text
    assert counts["input"] is None and counts["output"] is None
    assert counts["model"] == "gemini-chat"


def test_an_answer_can_be_capped(fake):
    list(llm.stream("chat", "Explain it.", max_output_tokens=4000))
    assert fake.requests[0]["config"].max_output_tokens == 4000


def test_no_model_set_means_unavailable(fake, monkeypatch):
    monkeypatch.delenv("CHAT_MODEL")
    with pytest.raises(llm.Unavailable, match="CHAT_MODEL"):
        list(llm.stream("chat", "Hello"))
    assert not llm.available("chat")
    assert llm.available("suggest")


def test_no_key_and_not_on_cloud_run_means_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-suggest")
    llm._client.cache_clear()
    try:
        with pytest.raises(llm.Unavailable, match="no key"):
            llm.generate("suggest", "Hello")
        assert not llm.available("suggest")
    finally:
        llm._client.cache_clear()


def test_on_cloud_run_the_service_account_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.setenv("K_SERVICE", "api")
    monkeypatch.setattr(llm.google.auth, "default", lambda scopes: ("service-creds", "rumi-test"))
    made = {}
    monkeypatch.setattr(llm.genai, "Client", lambda **kwargs: made.update(kwargs) or "client")
    llm._client.cache_clear()
    try:
        assert llm._client() == "client"
        assert made["project"] == "rumi-test" and made["credentials"] == "service-creds"
    finally:
        llm._client.cache_clear()
