from types import SimpleNamespace

import classify
import pytest


class FakeModels:
    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def generate_content(self, model, contents, config):
        self.sent.append((model, contents, config))
        if isinstance(self.answer, Exception):
            raise self.answer
        usage = SimpleNamespace(prompt_token_count=400, candidates_token_count=10,
                                thoughts_token_count=None)  # fmt: skip
        return SimpleNamespace(text=self.answer, usage_metadata=usage)


def classifier(answer):
    models = FakeModels(answer)
    return classify.Classifier(SimpleNamespace(models=models)), models


def test_the_type_from_the_title_and_summary_only():
    c, models = classifier('{"type": "release"}')
    assert c.type_of("Introducing a model", "It is open.") == "release"
    [(model, contents, config)] = models.sent
    assert model == classify.MODEL
    assert contents == "Title: Introducing a model\nSummary: It is open."
    assert config.response_json_schema == classify.SCHEMA
    assert (c.calls, c.tokens) == (1, {"input": 400, "output": 10, "thinking": 0})
    c.type_of("A title", "")
    assert models.sent[-1][1].endswith("Summary: (none)")


@pytest.mark.parametrize("answer", ['{"type": "gossip"}', "not json", None, "{}"])
def test_an_answer_without_a_type_is_no_answer(answer):
    c, _ = classifier(answer)
    with pytest.raises(classify.NoAnswer):
        c.type_of("A title", "A summary.")
    assert (c.calls, c.failures) == (0, 1)


def test_an_error_is_unavailable_not_no_answer():
    c, _ = classifier(RuntimeError("503"))
    with pytest.raises(classify.Unavailable) as raised:
        c.type_of("A title", "A summary.")
    assert not isinstance(raised.value, classify.NoAnswer) and c.failures == 1


def test_no_credentials_is_unavailable(monkeypatch):
    monkeypatch.setattr(classify, "KEY_FILE", "/nonexistent/key.json")
    import google.auth

    def no_account(scopes):
        raise google.auth.exceptions.DefaultCredentialsError("none")

    monkeypatch.setattr(google.auth, "default", no_account)
    with pytest.raises(classify.Unavailable, match="no Gemini credentials"):
        classify.Classifier().type_of("A title", "")


def test_a_new_prompt_text_asks_again():
    assert classify.prompt_id(classify.PROMPT + " ") != classify.PROMPT_ID == classify.prompt_id()
