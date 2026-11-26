"""Tests for the search client's live mode, with a fake search and a fake items table
(no database or embed service needed)."""

from datetime import UTC, date, datetime

import psycopg
import pytest
import search as retrieval
import search_client
from fastapi.testclient import TestClient
from main import app
from models import Figure

client = TestClient(app)

FIGURE_URL = "https://arxiv.org/html/2610.00001v1/x1.png"

# As _paper_rows returns them: the items table's columns, plus the paper's first figures.
PAPERS = {
    "arxiv:2610.00001": {
        "item_id": "arxiv:2610.00001",
        "title": "Long-context retrieval",
        "abstract": "We study long\ncontexts. " + "More words. " * 100,
        "published_at": datetime(2026, 10, 9, 17, 0, tzinfo=UTC),
        "details": {"authors": ["A. One", "B. Two"], "primary_category": "cs.CL"},
        "figures": [Figure(url=FIGURE_URL, caption="Figure 1: Overview.")],
    },
    "arxiv:2610.00002": {
        "item_id": "arxiv:2610.00002",
        "title": "Dense retrievers",
        "abstract": "Short abstract.",
        "published_at": datetime(2026, 10, 9, 17, 0, tzinfo=UTC),
        "details": {"authors": ["C. Three"], "primary_category": "cs.IR"},
        "figures": [],
    },
}


def chunk(item_id: str, n: int, section_path: list[str]) -> retrieval.Result:
    paper = PAPERS[item_id]
    return retrieval.Result(
        chunk_id=f"{item_id}#c{n:04d}", item_id=item_id, title=paper["title"], url="",
        authors=paper["details"]["authors"], published_at=paper["published_at"],
        section_path=section_path, text=f"Passage {n} of {item_id}.", score=1 - n / 100,
    )  # fmt: skip


class FakeConnection:
    """The items table's latest day, for search_client.day()."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        return self

    def fetchone(self):
        return {"day": date(2026, 10, 9)}


@pytest.fixture(autouse=True)
def live(monkeypatch, fake_accounts):
    """Live mode, with search.search(), the items table and the accounts tables replaced by
    fakes."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    # Best first: two chunks of paper 1, then paper 2.
    chunks = [chunk("arxiv:2610.00001", 1, ["3 Method"]),
              chunk("arxiv:2610.00001", 2, ["4 Results"]),
              chunk("arxiv:2610.00002", 3, [])]  # fmt: skip
    monkeypatch.setattr(retrieval, "search", lambda query, limit: chunks)
    monkeypatch.setattr(retrieval, "connect", FakeConnection)
    monkeypatch.setattr(search_client, "_paper_rows",
                        lambda ids: {i: PAPERS[i] for i in ids if i in PAPERS})  # fmt: skip
    search_client._reasons.clear()


def test_chunks_become_one_item_per_paper_in_rank_order():
    items = search_client.search("long contexts", limit=5)
    assert [item.id for item in items] == ["arxiv:2610.00001", "arxiv:2610.00002"]
    assert search_client.search("long contexts", limit=1)[0].id == "arxiv:2610.00001"


def test_papers_below_the_minimum_score_are_left_out(monkeypatch):
    near = chunk("arxiv:2610.00001", 1, [])
    below = search_client.MIN_SCORE - 0.01
    far = chunk("arxiv:2610.00002", 3, []).model_copy(update={"score": below})
    monkeypatch.setattr(retrieval, "search", lambda query, limit: [near, far])
    assert [item.id for item in search_client.search("long contexts")] == ["arxiv:2610.00001"]


def test_item_fields_come_from_the_paper_and_its_best_chunk():
    first, second = search_client.search("long contexts")
    assert first.section == "relevant"
    assert first.category == "cs.CL"
    assert first.authors == ["A. One", "B. Two"]
    assert first.submitted_date == "2026-10-09"
    assert first.abstract.startswith("We study long contexts.")  # line break removed
    assert len(first.summary) <= 220 and first.summary.endswith("...")
    assert first.reason_short == "Closest passage: 3 Method"  # the best chunk, not the second
    assert "Passage 1" in first.reason_long
    assert second.reason_short == "Closest passage: the title block"  # a chunk with no section


def test_detail_page_keeps_the_reason_from_the_digest():
    search_client.search("long contexts")
    item = search_client.get_item("arxiv:2610.00001")
    assert item.reason_short == "Closest passage: 3 Method"
    assert search_client.get_item("arxiv:0000.00000") is None


def test_the_paper_page_gets_the_papers_figures():
    figures = client.get("/items/arxiv:2610.00001").json()["figures"]
    assert figures == [{"url": FIGURE_URL, "caption": "Figure 1: Overview."}]
    assert client.get("/items/arxiv:2610.00002").json()["figures"] == []


def test_each_user_sees_the_reasons_of_their_own_search():
    search_client.search("long contexts", user_id="uid-ada")
    assert (
        search_client.get_item("arxiv:2610.00001", "uid-ada").reason_short
        == "Closest passage: 3 Method"
    )
    assert search_client.get_item("arxiv:2610.00001", "uid-grace").reason_short is None


def test_must_see_stays_mock_in_live_mode():
    headline = search_client.must_see()[0]
    assert search_client.get_item(headline.id) == headline


def test_digest_route_in_live_mode():
    client.post("/profile", json={"interests": "long-context retrieval"})
    digest = client.get("/digest").json()
    assert digest["date"] == "2026-10-09"  # the papers' day, not today
    assert [item["id"] for item in digest["relevant"]] == ["arxiv:2610.00001", "arxiv:2610.00002"]
    assert len(digest["must_see"]) == 2
    assert client.get("/items/arxiv:2610.00002").json()["title"] == "Dense retrievers"


def test_a_service_down_is_a_503(monkeypatch):
    def down(query, limit):
        raise psycopg.OperationalError("connection timeout expired")

    monkeypatch.setattr(retrieval, "search", down)
    client.post("/profile", json={"interests": "long-context retrieval"})
    response = client.get("/digest")
    assert response.status_code == 503
    assert "connection timeout expired" in response.json()["detail"]
