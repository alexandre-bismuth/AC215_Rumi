"""Tests for the routes behind the app's pages (run: uv run pytest).

The accounts tables are replaced by dicts (fake_accounts in conftest.py), empty at each test;
test_accounts.py runs these routes on a real Postgres.
"""

import accounts
import psycopg
import pytest
from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
from main import app
from psycopg_pool import PoolTimeout

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fake_accounts", "fake_home")


def test_health_says_ok(database_up):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "sign_in": "optional"}


def test_health_says_when_the_database_is_down(monkeypatch):
    def down():
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(accounts.search, "connect", down)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json() == {"status": "database unavailable", "sign_in": "optional"}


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


def test_digest_has_the_papers_matched_to_the_profile_with_their_reasons():
    client.post("/profile", json={"interests": "retrieval"})
    relevant = client.get("/digest").json()["relevant"]
    assert len(relevant) == 6
    assert all(item["reason_short"] for item in relevant)


def test_item_detail_and_unknown_id():
    assert client.get("/items/arxiv:2506.05176").json()["title"].startswith("Qwen3 Embedding")
    assert client.get("/items/arxiv:0000.00000").status_code == 404


def test_feedback_is_recorded(fake_accounts):
    response = client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "up"})
    assert response.json() == {"saved": True}
    assert fake_accounts == {("dev-user", "arxiv:2506.05176"): "up"}


def test_a_vote_can_be_taken_back(fake_accounts):
    client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "up"})
    assert client.delete("/feedback/arxiv:2506.05176").status_code == 204
    assert fake_accounts == {}
    assert client.get("/items/arxiv:2506.05176").json()["vote"] is None
    assert client.delete("/feedback/arxiv:2506.05176").status_code == 204  # none left: still done


def test_votes_come_back_with_the_digest_and_the_paper():
    client.post("/profile", json={"interests": "retrieval"})
    client.post("/feedback", json={"item_id": "arxiv:2112.01488", "vote": "down"})
    votes = {item["id"]: item["vote"] for item in client.get("/digest").json()["relevant"]}
    assert votes.pop("arxiv:2112.01488") == "down"
    assert set(votes.values()) == {None}  # the papers not voted on
    assert client.get("/items/arxiv:2112.01488").json()["vote"] == "down"
    assert client.get("/items/arxiv:2506.05176").json()["vote"] is None


@pytest.mark.parametrize("item_id", ["", "2506.05176", "arxiv:", "arxiv:a b", "x" * 101])
def test_feedback_needs_a_paper_id(item_id):
    response = client.post("/feedback", json={"item_id": item_id, "vote": "up"})
    assert response.status_code == 422


def test_feedback_vote_must_be_up_or_down():
    response = client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "maybe"})
    assert response.status_code == 422


def test_email_preview_without_a_profile_has_no_items():
    assert "Read in Rumi" not in client.get("/email/preview").text


def test_email_preview_lists_the_picks_with_links():
    client.post("/profile", json={"interests": "retrieval"})
    response = client.get("/email/preview")
    assert response.headers["content-type"].startswith("text/html")
    html = response.text
    assert html.count("Read in Rumi") == 5  # app_routes.DIGEST_SIZE
    assert "http://localhost:3000/items/arxiv:2506.05176" in html  # the first pick
    assert "arxiv:2501.12948" not in html  # "Must see" is example papers: left out
    assert "http://localhost:3000/account#email" in html  # where to turn it off


def test_a_database_down_is_a_503_even_in_mock_mode(monkeypatch):
    def down(user_id):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(accounts, "get_profile", down)
    response = client.get("/digest")
    assert response.status_code == 503
    assert "connection refused" not in response.json()["detail"]  # logged, not sent


@pytest.mark.parametrize("error", [
    psycopg.InterfaceError("the connection is closed"),
    PoolTimeout("couldn't get a connection after 5.00 sec"),  # every pooled connection busy
    genai_errors.ServerError(503, {"error": {"message": "overloaded", "status": "UNAVAILABLE"}}),
])  # fmt: skip
def test_a_service_down_is_a_503_with_a_plain_message(monkeypatch, caplog, error):
    def down(user_id):
        raise error

    monkeypatch.setattr(accounts, "get_profile", down)
    response = client.get("/digest")
    assert response.status_code == 503
    assert response.json()["detail"] == "Service unavailable: try again in a minute"
    assert type(error).__name__ in caplog.text and "overloaded" not in caplog.text
