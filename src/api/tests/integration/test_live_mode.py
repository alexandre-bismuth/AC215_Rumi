"""Tests for the search client's live mode, with a fake search and a fake items table
(no database or embed service needed)."""

from datetime import UTC, date, datetime

import accounts
import psycopg
import pytest
import ranking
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
        "kind": "paper",
        "source": "arxiv",
        "url": "https://arxiv.org/abs/2610.00001",
        "title": "Long-context retrieval",
        "abstract": "We study long\ncontexts. " + "More words. " * 100,
        "published_at": datetime(2026, 10, 9, 17, 0, tzinfo=UTC),
        "details": {"authors": ["A. One", "B. Two"], "primary_category": "cs.CL"},
        "day": date(2026, 10, 9),
        "figures": [Figure(url=FIGURE_URL, caption="Figure 1: Overview.")],
    },
    "arxiv:2610.00002": {
        "item_id": "arxiv:2610.00002",
        "kind": "paper",
        "source": "arxiv",
        "url": "https://arxiv.org/abs/2610.00002",
        "title": "Dense retrievers",
        "abstract": "Short abstract.",
        "published_at": datetime(2026, 10, 9, 17, 0, tzinfo=UTC),
        "details": {"authors": ["C. Three"], "primary_category": "cs.IR"},
        "day": date(2026, 10, 9),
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


# The passage of a paper closest to the user's stored profile vector (search_client.CLOSEST_SQL).
CLOSEST = {"section_path": ["3 Method"], "text": "Passage 1 of arxiv:2610.00001.", "score": 0.99}


class FakeConnection:
    """The closest passage, and each paper's best passage for a vector moved by votes."""

    closest = CLOSEST
    voted = ()  # rows of VOTED_SQL; set by the tests that need them

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.sql = sql
        return self

    def fetchone(self):
        return self.closest

    def __iter__(self):
        return iter(self.voted if self.sql == search_client.VOTED_SQL else [])


@pytest.fixture(autouse=True)
def live(monkeypatch, fake_accounts, fake_home):
    """Live mode, with search.search(), the items table, the front page's days (one), hot (none)
    and the accounts tables replaced by fakes."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    # Best first: two chunks of paper 1, then paper 2.
    chunks = [chunk("arxiv:2610.00001", 1, ["3 Method"]),
              chunk("arxiv:2610.00001", 2, ["4 Results"]),
              chunk("arxiv:2610.00002", 3, [])]  # fmt: skip
    monkeypatch.setattr(retrieval, "search", lambda query, limit, day, vector: chunks)
    monkeypatch.setattr(retrieval, "embed_profile", lambda text: [0.1])
    monkeypatch.setattr(retrieval, "connect", FakeConnection)
    monkeypatch.setattr(search_client, "_paper_rows",
                        lambda ids: {i: PAPERS[i] for i in ids if i in PAPERS})  # fmt: skip
    day = date(2026, 10, 9)
    days = ranking.Days(day, day, [day])
    monkeypatch.setattr(search_client, "_days", lambda: days)
    monkeypatch.setattr(search_client, "_window_hot", lambda: (days, {}))
    monkeypatch.setattr(search_client, "_best_passages", lambda ids, vector: {})
    monkeypatch.setattr(search_client, "_dealt_with", lambda user_id, ids, newest: set())


def test_chunks_become_one_item_per_paper_in_rank_order():
    items = search_client.search("long contexts", limit=5)
    assert [item.id for item in items] == ["arxiv:2610.00001", "arxiv:2610.00002"]
    assert search_client.search("long contexts", limit=1)[0].id == "arxiv:2610.00001"


def test_older_days_add_only_their_hot_items_compared_directly(monkeypatch):
    """Today is searched; of an older day, only the items hot enough to stay are compared with
    the profile, and kept if close enough."""
    today, friday = date(2026, 11, 23), date(2026, 11, 20)
    old = {**PAPERS["arxiv:2610.00002"], "item_id": "arxiv:old", "day": friday}
    rows = {**PAPERS, "arxiv:old": old, "arxiv:far": {**old, "item_id": "arxiv:far"}}
    hot = {"arxiv:old": (friday, 2.0), "arxiv:far": (friday, 2.0), "arxiv:cold": (friday, 0.5)}
    searched, compared = [], []
    monkeypatch.setattr(search_client, "_window_hot",
                        lambda: (ranking.Days(today, today, [today, friday]), hot))  # fmt: skip
    monkeypatch.setattr(retrieval, "search",
                        lambda query, limit, day, vector: searched.append(day) or [])  # fmt: skip

    def best(ids, vector):
        compared.extend(ids)
        return {"arxiv:old": (0.7, ["2 Method"], "A passage."), "arxiv:far": (0.3, [], "Far.")}

    monkeypatch.setattr(search_client, "_best_passages", best)
    monkeypatch.setattr(search_client, "_paper_rows", lambda ids: {i: rows[i] for i in ids})
    _, found = search_client.front("long contexts")
    assert searched == [today] and sorted(compared) == ["arxiv:far", "arxiv:old"]
    assert [(item.id, item.day, rel, hot) for item, rel, hot in found] == [
        ("arxiv:old", "2026-11-20", 0.7, 2.0)]  # fmt: skip
    assert found[0][0].reason_short == "Closest passage: 2 Method"


def test_what_the_reader_dealt_with_is_left_out_of_the_page(monkeypatch):
    monkeypatch.setattr(search_client, "_dealt_with",
                        lambda user_id, ids, newest: {"arxiv:2610.00001"})  # fmt: skip
    assert [i.id for i in search_client.search("long contexts", user_id="uid-ada")] == [
        "arxiv:2610.00002"]  # fmt: skip


def test_papers_below_the_minimum_score_are_left_out(monkeypatch):
    near = chunk("arxiv:2610.00001", 1, [])
    below = search_client.MIN_SCORE - 0.01
    far = chunk("arxiv:2610.00002", 3, []).model_copy(update={"score": below})
    monkeypatch.setattr(retrieval, "search", lambda query, limit, day, vector: [near, far])
    assert [item.id for item in search_client.search("long contexts")] == ["arxiv:2610.00001"]


def test_votes_reorder_the_papers_but_never_change_how_many_show(monkeypatch):
    # Paper 1 is closer to the profile; the user's votes moved the vector toward paper 2.
    monkeypatch.setattr(accounts, "with_votes", lambda user_id, vector: [0.9])
    monkeypatch.setattr(FakeConnection, "voted", [{"item_id": "arxiv:2610.00001", "score": 0.6},
                                                  {"item_id": "arxiv:2610.00002", "score": 0.8}])  # fmt: skip
    ranked = search_client.search("long contexts", user_id="uid-ada")
    assert [item.id for item in ranked] == ["arxiv:2610.00002", "arxiv:2610.00001"]
    assert search_client.search("long contexts", limit=1, user_id="uid-ada")[0].id == (
        "arxiv:2610.00002"  # the votes choose which papers fill the places
    )
    # The cutoff stays on the profile alone: a paper under it stays out, whatever the votes.
    near = chunk("arxiv:2610.00001", 1, [])
    far = chunk("arxiv:2610.00002", 3, []).model_copy(
        update={"score": search_client.MIN_SCORE - 0.01}
    )
    monkeypatch.setattr(retrieval, "search", lambda query, limit, day, vector: [near, far])
    ranked = search_client.search("long contexts", user_id="uid-ada")
    assert [item.id for item in ranked] == ["arxiv:2610.00001"]


def test_without_votes_the_profile_alone_ranks(monkeypatch):
    monkeypatch.setattr(FakeConnection, "voted", [{"item_id": "arxiv:2610.00002", "score": 0.9}])
    ranked = search_client.search("long contexts", user_id="uid-ada")  # with_votes gives None
    assert [item.id for item in ranked] == ["arxiv:2610.00001", "arxiv:2610.00002"]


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


def test_detail_page_shows_the_passage_closest_to_the_profile(monkeypatch):
    item = search_client.get_item("arxiv:2610.00001", "uid-ada")
    assert item.reason_short == "Closest passage: 3 Method"  # the front page's reason
    assert search_client.get_item("arxiv:0000.00000") is None
    # Too far from the profile for the front page, or no stored vector: no reason.
    monkeypatch.setattr(FakeConnection, "closest", {**CLOSEST, "score": 0.1})
    assert search_client.get_item("arxiv:2610.00001", "uid-ada").reason_short is None
    monkeypatch.setattr(FakeConnection, "closest", None)
    assert search_client.get_item("arxiv:2610.00001", "uid-ada").reason_short is None


def test_the_paper_page_gets_the_papers_figures():
    figures = client.get("/items/arxiv:2610.00001").json()["figures"]
    assert figures == [{"url": FIGURE_URL, "caption": "Figure 1: Overview."}]
    assert client.get("/items/arxiv:2610.00002").json()["figures"] == []


def test_a_profile_is_embedded_once_until_its_text_changes(monkeypatch):
    embedded, searched = [], []
    monkeypatch.setattr(retrieval, "embed_profile", lambda text: embedded.append(text) or [0.5])
    monkeypatch.setattr(retrieval, "search",
                        lambda query, limit, day, vector: searched.append(vector) or [])  # fmt: skip
    for text in ("long contexts", "long contexts", "graphs"):
        search_client.search(text, user_id="uid-ada")
    assert embedded == ["long contexts", "graphs"]
    assert searched == [[0.5]] * 3  # the stored vector, then a new one for the new text
    search_client.search("a typed search")  # no user: embedded once, nothing stored
    assert embedded[-1] == "a typed search" and len(embedded) == 3


def test_a_paper_gone_between_the_two_queries_is_left_out(monkeypatch):
    # index reloaded the day after the search found its chunks: paper 1 has no row any more.
    monkeypatch.setattr(search_client, "_paper_rows",
                        lambda ids: {i: PAPERS[i] for i in ids if i == "arxiv:2610.00002"})  # fmt: skip
    assert [item.id for item in search_client.search("long contexts")] == ["arxiv:2610.00002"]


def test_must_see_stays_mock_in_live_mode():
    headline = search_client.must_see()[0]
    assert search_client.get_item(headline.id) == headline


def test_digest_route_in_live_mode():
    client.post("/profile", json={"interests": "long-context retrieval"})
    digest = client.get("/digest").json()
    assert digest["date"] == "2026-10-09"  # the papers' day, not today
    assert [item["id"] for item in digest["relevant"]] == ["arxiv:2610.00001", "arxiv:2610.00002"]
    assert client.get("/items/arxiv:2610.00002").json()["title"] == "Dense retrievers"


def test_a_service_down_is_a_503_without_its_error_text(monkeypatch):
    def down(query, limit, day, vector):
        raise psycopg.OperationalError("connection to server at 10.0.0.3 timed out")

    monkeypatch.setattr(retrieval, "search", down)
    client.post("/profile", json={"interests": "long-context retrieval"})
    response = client.get("/digest")
    assert response.status_code == 503
    assert response.json()["detail"] == "Service unavailable: try again in a minute"
