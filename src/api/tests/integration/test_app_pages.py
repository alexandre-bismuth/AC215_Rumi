"""Tests for the routes behind the app's pages (run: uv run pytest).

The accounts tables are replaced by dicts (fake_accounts in conftest.py), empty at each test;
test_accounts.py runs these routes on a real Postgres.
"""

import accounts
import psycopg
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fake_accounts")


def test_health_says_ok():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "sign_in": "optional"}


def test_me_returns_development_user():
    response = client.get("/me")
    assert response.status_code == 200
    assert response.json()["id"] == "dev-user"


def test_profile_is_saved_and_read_back():
    sent = {"interests": "contrastive learning", "weekly_email": False, "timezone": "Europe/Paris"}
    assert client.post("/profile", json=sent).json() == sent
    assert client.get("/profile").json() == sent


def test_profile_needs_interests():
    assert client.post("/profile", json={"interests": ""}).status_code == 422
    assert client.post("/profile", json={"interests": "   "}).status_code == 422
    assert client.post("/profile", json={"interests": "x" * 2001}).status_code == 422


def test_profile_time_zone_must_be_known():
    sent = {"interests": "retrieval", "timezone": "Mars/Olympus"}
    assert client.post("/profile", json=sent).status_code == 422


def test_no_profile_yet_is_404():
    assert client.get("/profile").status_code == 404


def test_digest_has_both_sections_without_overlap():
    client.post("/profile", json={"interests": "retrieval"})
    body = client.get("/digest").json()
    must_see = {item["id"] for item in body["must_see"]}
    relevant = {item["id"] for item in body["relevant"]}
    assert len(must_see) == 2 and len(relevant) == 5
    assert must_see.isdisjoint(relevant)
    assert all(item["reason_short"] for item in body["relevant"])


def test_digest_without_profile_has_no_relevant_papers():
    body = client.get("/digest").json()
    assert len(body["must_see"]) == 2 and body["relevant"] == []


def test_item_detail_and_unknown_id():
    assert client.get("/items/arxiv:2506.05176").json()["title"].startswith("Qwen3 Embedding")
    assert client.get("/items/arxiv:0000.00000").status_code == 404


def test_feedback_is_recorded(fake_accounts):
    response = client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "up"})
    assert response.json() == {"saved": True}
    assert fake_accounts == {("dev-user", "arxiv:2506.05176"): "up"}


def test_votes_come_back_with_the_digest_and_the_paper():
    client.post("/profile", json={"interests": "retrieval"})
    client.post("/feedback", json={"item_id": "arxiv:2501.12948", "vote": "down"})  # a "Must see"
    body = client.get("/digest").json()
    votes = {item["id"]: item["vote"] for item in body["must_see"] + body["relevant"]}
    assert votes.pop("arxiv:2501.12948") == "down"
    assert set(votes.values()) == {None}  # the papers not voted on
    assert client.get("/items/arxiv:2501.12948").json()["vote"] == "down"
    assert client.get("/items/arxiv:2506.05176").json()["vote"] is None


def test_feedback_vote_must_be_up_or_down():
    response = client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "maybe"})
    assert response.status_code == 422


def test_email_preview_lists_both_sections_with_links():
    client.post("/profile", json={"interests": "retrieval"})
    response = client.get("/email/preview")
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert "Must see this week" in html and "Relevant to you" in html
    assert "http://localhost:3000/items/arxiv:2506.05176" in html
    assert "http://localhost:3000/account#email" in html  # where to turn it off


def test_a_database_down_is_a_503_even_in_mock_mode(monkeypatch):
    def down(user_id):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(accounts, "get_profile", down)
    response = client.get("/digest")
    assert response.status_code == 503
    assert "connection refused" in response.json()["detail"]
