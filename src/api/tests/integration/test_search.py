"""Tests for /search that need no database or GPU (run: uv run pytest)."""

from datetime import date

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
    score=0.62,
)


def test_search_route_returns_the_results(monkeypatch):
    calls = []
    monkeypatch.setattr(search, "search", lambda *args: calls.append(args) or [RESULT])
    monkeypatch.setattr(search, "passages_gone", lambda day: False)
    response = client.post("/search", json={"q": "accent classification", "limit": 3})
    assert response.status_code == 200
    assert response.json()[0]["chunk_id"] == "arxiv:2610.13440#c0005"
    client.post("/search", json={"q": "accent classification", "day": "2026-10-09"})
    # No day: the latest indexed (search() decides); a day comes as a date.
    assert calls == [
        ("accent classification", 3, None),
        ("accent classification", 10, date(2026, 10, 9)),
    ]


def test_search_route_rejects_an_empty_query_or_too_many_results():
    assert client.post("/search", json={"q": ""}).status_code == 422
    assert client.post("/search", json={"q": "x", "limit": 51}).status_code == 422


def test_search_route_takes_no_query_in_the_url():
    # The URL is logged; the query goes in the body.
    assert client.get("/search", params={"q": "x"}).status_code == 405


def test_a_profile_is_embedded_with_the_profile_instruction(monkeypatch):
    sent = []

    def post(url, json, headers, timeout):
        sent.append((url, json))
        return httpx.Response(
            200, json={"vectors": [[0.1, 0.2]]}, request=httpx.Request("POST", url)
        )

    monkeypatch.setattr(search, "EMBED_URL", "https://embed.test")
    monkeypatch.setattr(search, "embed_token", lambda: "token")
    monkeypatch.setattr(search.httpx, "post", post)
    assert search.embed_profile("accent classification") == [0.1, 0.2]
    assert sent == [
        ("https://embed.test/embed", {"texts": ["accent classification"], "kind": "profile"})
    ]


def test_a_search_needs_the_embed_service(monkeypatch):
    monkeypatch.setattr(search, "EMBED_URL", "")
    with pytest.raises(search.Unavailable, match="EMBED_URL"):
        search.embed_profile("x")
    # The route says what is missing, with a 503 rather than a bare 500.
    response = client.post("/search", json={"q": "x"})
    assert response.status_code == 503 and "EMBED_URL" in response.json()["detail"]


@pytest.mark.parametrize("answer", [{}, {"vectors": []}, {"vectors": "x"}, {"detail": "OOM"}])
def test_an_embed_answer_without_a_vector_is_a_503(monkeypatch, answer):
    def post(url, json, headers, timeout):
        return httpx.Response(200, json=answer, request=httpx.Request("POST", url))

    monkeypatch.setattr(search, "EMBED_URL", "http://embed:8080")
    monkeypatch.setattr(search.httpx, "post", post)
    with pytest.raises(search.Unavailable, match="without a vector"):
        search.embed_profile("x")
