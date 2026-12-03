"""Tests for the home's routes (home.py): the front page, its texts, Saved and paper search, with
the database replaced by dicts (fake_accounts, fake_home) and Gemini by a stub."""

import json

import home
import llm
import pytest
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fake_accounts")
PAPER = "arxiv:2506.05176"  # an example paper of mock mode


def test_the_front_page_has_the_picks_and_the_filters(fake_home):
    fake_home.follows["dev-user"] = [home.Topic(id="retrieval", name="Retrieval and embeddings")]
    fake_home.on[PAPER] = ["retrieval"]
    client.post("/profile", json={"interests": "retrieval"})
    page = client.get("/digest").json()
    assert page["has_profile"] and len(page["relevant"]) == 6
    assert page["sources"] == [{"id": "arxiv", "name": "arXiv", "count": 5},
                               {"id": "openai", "name": "OpenAI", "count": 1}]  # fmt: skip
    assert page["topics"] == [{"id": "retrieval", "name": "Retrieval and embeddings", "count": 1}]
    lead = page["relevant"][0]
    assert lead["id"] == PAPER and lead["headline"] == lead["title"]
    assert lead["why"] == "You follow Retrieval and embeddings."
    assert page["texts_pending"] == []  # no Gemini in the tests

    only = client.get("/digest", params={"topic": "retrieval"}).json()["relevant"]
    assert [item["id"] for item in only] == [PAPER]


def test_the_front_page_without_a_profile(fake_home):
    page = client.get("/digest").json()
    assert page["has_profile"] is False and page["relevant"] == []


def test_texts_are_written_for_the_ids_sent(fake_home, monkeypatch):
    answer = {
        "papers": [{"id": PAPER, "headline": "Qwen3 turns into a retriever", "summary": "S."}]
    }
    monkeypatch.setattr(llm, "generate", lambda *args, **kwargs: json.dumps(answer))
    response = client.post("/digest/texts", json={"ids": [PAPER, "arxiv:0000.00000"]})
    assert response.json() == {"written": 1}
    client.post("/profile", json={"interests": "retrieval"})
    assert client.get("/digest").json()["relevant"][0]["headline"] == "Qwen3 turns into a retriever"


def test_texts_are_written_only_for_the_latest_days_papers(fake_home, monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda *args, **kwargs: pytest.fail("Gemini called"))
    fake_home.older.add(PAPER)
    assert client.post("/digest/texts", json={"ids": [PAPER]}).json() == {"written": 0}


def test_texts_take_a_page_of_ids_at_most():
    assert client.post("/digest/texts", json={"ids": []}).status_code == 422
    too_many = [f"arxiv:{n}" for n in range(home.HOME_SIZE + 1)]
    assert client.post("/digest/texts", json={"ids": too_many}).status_code == 422


def test_a_paper_is_saved_listed_and_removed(fake_home):
    assert client.put(f"/saved/{PAPER}").status_code == 204
    assert client.put("/saved/arxiv:2501.12948").status_code == 204
    assert client.put(f"/saved/{PAPER}").status_code == 204  # again: no change
    saved = client.get("/saved").json()["items"]
    assert [item["id"] for item in saved] == ["arxiv:2501.12948", PAPER]  # last saved first
    assert all(item["saved"] for item in saved)
    assert client.delete(f"/saved/{PAPER}").status_code == 204
    assert [item["id"] for item in client.get("/saved").json()["items"]] == ["arxiv:2501.12948"]


def test_an_unknown_paper_cant_be_saved(fake_home):
    assert client.put("/saved/arxiv:0000.00000").status_code == 404
    assert fake_home.saved == {}


def test_search_finds_papers_and_marks_the_saved_ones(fake_home):
    fake_home.saved["dev-user"] = ["arxiv:2112.01488"]
    found = client.post("/search/papers", json={"q": "  ColBERT "}).json()["items"]
    assert [(item["id"], item["saved"]) for item in found] == [("arxiv:2112.01488", True)]


def test_search_in_live_mode_reads_the_ids_the_database_matched(fake_home, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    monkeypatch.setattr(home.search_client, "get_items", lambda ids: [])
    fake_home.matches = ["arxiv:1"]
    assert client.post("/search/papers", json={"q": "transformers"}).json() == {"items": []}


@pytest.mark.parametrize("q", ["", "   ", "x" * 201])
def test_search_needs_a_query(q):
    assert client.post("/search/papers", json={"q": q}).status_code == 422


def test_the_query_is_not_logged(fake_home, caplog):
    caplog.set_level("INFO")
    client.post("/search/papers", json={"q": "my secret project"})
    assert "secret" not in caplog.text and "paper search of 17 characters" in caplog.text


@pytest.mark.parametrize("method, path", [("GET", "/digest"), ("POST", "/digest/texts"),
                                          ("GET", "/saved"), ("PUT", f"/saved/{PAPER}"),
                                          ("DELETE", f"/saved/{PAPER}"),
                                          ("POST", "/search/papers")])  # fmt: skip
def test_every_home_route_needs_a_sign_in(monkeypatch, method, path):
    monkeypatch.setenv("SIGN_IN", "required")
    assert client.request(method, path, json={"ids": [PAPER], "q": "x"}).status_code == 401
