"""llm.py: which model each use calls, the fallbacks without a key, the token log, and the gate:
each call checked against the user's access and charged to them (invites.py is faked here;
test_invites.py runs it on Postgres)."""

import logging
from types import SimpleNamespace

import invites
import llm
import psycopg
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
def charges(monkeypatch):
    """Every user is "on", unless the test changes `state`. Kept: each hold (user, use, model,
    most), each settled charge (spend row, counts, dollars, estimated), each hold cancelled."""
    kept = SimpleNamespace(state="on", held=[], rows=[], cancelled=[])

    def reserve(*hold):
        kept.held.append(hold)
        return (kept.state, len(kept.held)) if kept.state == "on" else (kept.state, None)

    monkeypatch.setattr(invites, "access", lambda user_id: invites.Access(state=kept.state))
    monkeypatch.setattr(invites, "reserve", reserve)
    monkeypatch.setattr(invites, "settle", lambda *row: kept.rows.append(row))
    monkeypatch.setattr(invites, "cancel", kept.cancelled.append)
    return kept


@pytest.fixture
def fake(monkeypatch, charges):
    models = FakeModels()
    monkeypatch.setattr(llm, "_client", lambda: SimpleNamespace(models=models))
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-suggest")
    monkeypatch.setenv("SUGGEST_THINKING", "medium")
    monkeypatch.setenv("CHAT_MODEL", "gemini-chat")
    monkeypatch.delenv("CHAT_THINKING", raising=False)
    return models


def test_each_use_calls_its_own_model_and_thinking_level(fake):
    assert llm.generate("suggest", "Write a headline.", user_id="ada") == "An answer."
    assert "".join(llm.stream("chat", "Explain it.", user_id="ada")) == "An answer."
    suggest, chat = fake.requests
    assert suggest["model"] == "gemini-suggest"
    assert suggest["config"].thinking_config.thinking_level == "MEDIUM"
    assert chat["model"] == "gemini-chat"
    assert chat["config"].thinking_config.thinking_level == "LOW"  # the default


def test_a_schema_asks_for_json_and_a_system_text_is_passed(fake):
    schema = {"type": "object", "properties": {"headline": {"type": "string"}}}
    llm.generate(
        "suggest", "Paper text", system="You write headlines.", schema=schema, user_id="ada"
    )
    config = fake.requests[0]["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == schema
    assert config.system_instruction == "You write headlines."


def test_tokens_are_logged_but_never_the_text(fake, caplog):
    with caplog.at_level(logging.INFO, logger="llm"):
        llm.generate("suggest", "A private description", user_id="ada")
        list(llm.stream("chat", "A private question", user_id="ada"))
    assert "120 input tokens (20 cached), 8 output + 30 thinking" in caplog.text
    assert "private" not in caplog.text and "An answer" not in caplog.text


def test_the_caller_can_get_the_token_counts(fake):
    whole, streamed = {}, {}
    llm.generate("suggest", "Write a headline.", usage=whole, user_id="ada")
    pieces = llm.stream("chat", "Explain it.", usage=streamed, user_id="ada")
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
        pieces = llm.stream("chat", "Explain it.", usage=counts, user_id="ada")
        assert next(pieces) == "An "
        pieces.close()  # the reader pressed Stop
    assert "gemini chat gemini-chat: 120 input tokens" in caplog.text
    assert counts["output"] == 8


def test_a_stream_stopped_before_any_count_says_unknown(fake, caplog):
    # As on Vertex: the counts come only with the last piece, and the reader stops before it.
    counts = {}
    with caplog.at_level(logging.INFO, logger="llm"):
        pieces = llm.stream("chat", "Explain it.", usage=counts, user_id="ada")
        next(pieces)
        pieces.close()
    assert "stopped before Gemini reported its tokens" in caplog.text
    assert counts["input"] is None and counts["output"] is None
    assert counts["model"] == "gemini-chat"


def test_an_answer_can_be_capped(fake):
    list(llm.stream("chat", "Explain it.", max_output_tokens=4000, user_id="ada"))
    assert fake.requests[0]["config"].max_output_tokens == 4000


def test_no_model_set_means_unavailable(fake, monkeypatch):
    monkeypatch.delenv("CHAT_MODEL")
    with pytest.raises(llm.Unavailable, match="CHAT_MODEL"):
        list(llm.stream("chat", "Hello", user_id="ada"))
    assert not llm.available("chat")
    assert llm.available("suggest")


def test_no_key_and_not_on_cloud_run_means_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-suggest")
    llm._client.cache_clear()
    try:
        with pytest.raises(llm.Unavailable, match="no key"):
            llm.generate("suggest", "Hello", user_id="ada")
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


@pytest.mark.parametrize("state", ["none", "requested", "declined", "used_up"])
def test_a_user_without_access_never_reaches_gemini(fake, charges, state):
    charges.state = state
    with pytest.raises(llm.NotAllowed) as refused:
        llm.generate("suggest", "Write a headline.", user_id="ada")
    assert refused.value.state == state
    with pytest.raises(llm.NotAllowed):
        llm.stream("chat", "Explain it.", user_id="ada")  # refused at once, not at the first piece
    assert isinstance(refused.value, llm.Unavailable)  # so every caller's fallback applies
    assert not llm.available("chat", "ada") and llm.available("chat")
    assert fake.requests == [] and charges.rows == []  # asked to hold, refused, never charged


def test_without_a_key_the_access_isnt_even_read(monkeypatch, tmp_path):
    monkeypatch.setattr(llm, "KEY_FILE", str(tmp_path / "missing.json"))
    monkeypatch.delenv("K_SERVICE", raising=False)
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-suggest")
    monkeypatch.setattr(invites, "access", lambda user_id: pytest.fail("read the database"))
    llm._client.cache_clear()
    try:
        assert not llm.available("suggest", "ada")
    finally:
        llm._client.cache_clear()


def test_each_call_holds_its_most_then_is_charged_to_its_user_at_list_price(fake, charges,
                                                                           monkeypatch):  # fmt: skip
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-4-hydrogen")
    llm.generate("suggest", "x" * 4000, max_output_tokens=1000, user_id="ada")
    list(llm.stream("chat", "Explain it.", user_id="bob"))
    (user, use, model, most), chat_hold = charges.held
    assert (user, use, model) == ("ada", "suggest", "gemini-4-hydrogen")
    # The most: 1,000 tokens sent at $1.50 per 1M, 1,000 output tokens at $7.50 per 1M.
    assert most == pytest.approx((1000 * 1.50 + 1000 * 7.50) / 1e6)
    assert chat_hold[:3] == ("bob", "chat", "gemini-chat")
    assert chat_hold[3] == pytest.approx(llm.cost("gemini-chat", {
        "input": 2, "output": llm.RESERVE_OUTPUT, "thinking": 0}))  # fmt: skip
    (spend, _, dollars, estimated), (chat_spend, *_) = charges.rows
    assert (spend, chat_spend, estimated) == (1, 2, False)
    # 120 input tokens at $1.50 per 1M, 8 output + 30 thinking at $7.50 per 1M.
    assert dollars == pytest.approx((120 * 1.50 + 38 * 7.50) / 1e6)


def test_a_call_that_fails_is_charged_nothing(fake, charges, monkeypatch):
    def refused(model, contents, config):
        raise RuntimeError("429 Resource exhausted")

    def refused_stream(model, contents, config):
        raise RuntimeError("429 Resource exhausted")
        yield  # a generator, as the real one

    monkeypatch.setattr(fake, "generate_content", refused)
    monkeypatch.setattr(fake, "generate_content_stream", refused_stream)
    with pytest.raises(RuntimeError):
        llm.generate("suggest", "Write a headline.", user_id="ada")
    with pytest.raises(RuntimeError):
        list(llm.stream("chat", "Explain it.", user_id="ada"))
    assert charges.cancelled == [1, 2] and charges.rows == []


def test_a_stream_never_read_holds_nothing(fake, charges):
    llm.stream("chat", "Explain it.", user_id="ada").close()
    assert charges.held == []


def test_a_model_without_a_price_is_charged_the_highest(caplog):
    counts = {"input": 1_000_000, "output": 1_000_000, "thinking": 0}
    assert llm.cost("gemini-3.5-flash-lite", counts) == pytest.approx(2.80)
    assert llm.cost("gemini-9-unknown", counts) == pytest.approx(18.00)  # Neon's prices
    assert "no price for gemini-9-unknown" in caplog.text


def test_a_stream_stopped_before_its_counts_is_charged_a_guess(fake, charges):
    pieces = llm.stream("chat", "x" * 400, system="y" * 400, user_id="ada")
    assert next(pieces) == "An "
    pieces.close()
    ((_, counts, dollars, estimated),) = charges.rows
    # Thinking isn't seen, so a stop is charged a typical amount of it, not nothing.
    assert estimated and counts == {"input": 200, "output": 0, "thinking": llm.STOPPED_THINKING}
    assert dollars > 0


def test_an_answer_is_kept_when_its_charge_cant_be_written(fake, monkeypatch, caplog):
    def down(*row):
        raise psycopg.OperationalError("database down")

    monkeypatch.setattr(invites, "settle", down)
    assert llm.generate("suggest", "Write a headline.", user_id="ada") == "An answer."
    # An error, so it shows: the row keeps the call's most, never less.
    assert "gemini suggest call not settled: OperationalError" in caplog.text
    assert caplog.records[-1].levelname == "ERROR"
