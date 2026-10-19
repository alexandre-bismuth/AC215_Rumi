"""Tests for the app routes and the search client (run: uv run pytest)."""

import pytest
import search_client
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health_says_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_me_returns_development_user():
    response = client.get("/me")
    assert response.status_code == 200
    assert response.json()["id"] == "dev-user"


def test_mock_search_returns_five_relevant_items(monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "mock")
    items = search_client.search("contrastive learning for retrieval")
    assert len(items) == 5
    assert all(item.section == "relevant" for item in items)
    assert all(item.reason_short for item in items)  # relevant items explain why


def test_must_see_items_have_no_reason():
    items = search_client.must_see()
    assert len(items) == 2
    assert all(item.reason_short is None for item in items)


def test_no_item_is_in_both_sections(monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "mock")
    relevant = {item.id for item in search_client.search("anything", limit=100)}
    headlines = {item.id for item in search_client.must_see(limit=100)}
    assert relevant.isdisjoint(headlines)


def test_get_item_by_id():
    assert search_client.get_item("arxiv:2506.05176").title.startswith("Qwen3 Embedding")
    assert search_client.get_item("arxiv:0000.00000") is None


def test_unknown_search_mode_is_an_error(monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "typo")
    with pytest.raises(ValueError):
        search_client.search("x")
