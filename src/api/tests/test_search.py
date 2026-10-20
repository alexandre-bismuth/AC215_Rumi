"""Tests for /search that need no database or GPU (run: uv run pytest)."""

import httpx
import pytest
import search
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

RESULT = search.Result(
    chunk_id="arxiv:2610.13440#c0005",
    item_id="arxiv:2610.13440",
    title="Revisiting Accent Classification with DistilHuBERT",
    url="https://arxiv.org/abs/2610.13440",
    authors=["A. Author"],
    published_at="2026-10-09T00:00:00Z",
    section_path=["2 Related Work"],
    text="Accent classification ...",
    score=0.0325,
    found_by=["keyword", "vector"],
)


def test_search_route_returns_the_results(monkeypatch):
    calls = []
    monkeypatch.setattr(search, "search", lambda q, limit: calls.append((q, limit)) or [RESULT])
    response = client.get("/search", params={"q": "accent classification", "limit": 3})
    assert response.status_code == 200
    assert response.json()[0]["chunk_id"] == "arxiv:2610.13440#c0005"
    assert calls == [("accent classification", 3)]


def test_search_route_rejects_an_empty_query_or_too_many_results():
    assert client.get("/search", params={"q": ""}).status_code == 422
    assert client.get("/search", params={"q": "x", "limit": 51}).status_code == 422


def test_a_query_is_embedded_with_the_query_instruction(monkeypatch):
    sent = []

    def post(url, json, headers, timeout):
        sent.append((url, json))
        return httpx.Response(
            200, json={"vectors": [[0.1, 0.2]]}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(search, "EMBED_URL", "https://embed.test")
    monkeypatch.setattr(search, "embed_token", lambda: "token")
    monkeypatch.setattr(search.httpx, "post", post)
    assert search.embed_query("accent classification") == [0.1, 0.2]
    assert sent == [
        ("https://embed.test/embed", {"texts": ["accent classification"], "kind": "query"})
    ]


def test_a_query_needs_the_embed_service(monkeypatch):
    monkeypatch.setattr(search, "EMBED_URL", "")
    with pytest.raises(search.Unavailable, match="EMBED_URL"):
        search.embed_query("x")
    # The route says what is missing, with a 503 rather than a bare 500.
    response = client.get("/search", params={"q": "x"})
    assert response.status_code == 503 and "EMBED_URL" in response.json()["detail"]
