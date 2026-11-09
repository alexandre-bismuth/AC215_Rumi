from pathlib import Path

import main
import numpy as np
import pytest
from fastapi.testclient import TestClient


class StubModel:
    """Stands in for Qwen3 so tests don't download 1.2 GB: one vector per text."""

    def __init__(self):
        self.prompt_names = []

    def encode(self, texts, prompt_name=None, **kwargs):
        self.prompt_names.append(prompt_name)
        return np.array([[float(len(t)), 0.0] for t in texts])


@pytest.fixture
def stub(monkeypatch):
    model = StubModel()
    monkeypatch.setattr(main, "model", model)
    return model


@pytest.fixture
def client(stub):
    with TestClient(main.app) as client:  # runs the lifespan, which keeps the stub
        yield client


def test_health_reports_the_model(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["model_revision"] == main.MODEL_REVISION
    assert body["device"] in ("cpu", "cuda")


def test_documents_are_embedded_without_a_prompt(client, stub):
    response = client.post("/embed", json={"texts": ["ab", "abc"]})
    assert response.status_code == 200
    assert response.json() == {"vectors": [[2.0, 0.0], [3.0, 0.0]]}
    assert stub.prompt_names == [None]


def test_profiles_get_the_profile_prompt(client, stub):
    client.post("/embed", json={"texts": ["I study accents."], "kind": "profile"})
    assert stub.prompt_names == ["profile"]


def test_the_profile_prompt_is_the_one_training_uses():
    train = Path(__file__).parents[2] / "train" / "train.py"
    assert repr(main.PROFILE_PROMPT)[1:-1] in train.read_text()


@pytest.mark.parametrize("texts", [[], ["x"] * (main.MAX_TEXTS + 1)])
def test_empty_or_oversized_requests_are_refused(client, texts):
    assert client.post("/embed", json={"texts": texts}).status_code == 422
