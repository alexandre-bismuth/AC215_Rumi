"""Items other than arXiv papers: mock mode's example announcement opens, can be saved and voted
on, and is named by its own source and kind, while arXiv papers keep their links and labels. No
database: the accounts and the home's tables are faked (conftest.py)."""

from datetime import UTC, date, datetime

import app_routes
import pytest
import search_client
from fastapi.testclient import TestClient
from main import app
from models import Item
from pydantic import ValidationError

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fake_accounts", "fake_home")
NEWS = "openai:new-embedding-models-and-api-updates"  # the example announcement of mock mode
PAPER = "arxiv:2506.05176"


def test_an_announcement_opens_with_its_source_and_its_own_link():
    item = client.get(f"/items/{NEWS}").json()
    assert (item["kind"], item["source"], item["source_name"]) == (
        "announcement",
        "openai",
        "OpenAI",
    )
    assert item["url"] == "https://openai.com/index/new-embedding-models-and-api-updates/"
    assert item["authors"] == [] and item["category"] == ""


def test_an_arxiv_paper_keeps_its_link_and_name():
    item = client.get(f"/items/{PAPER}").json()
    assert (item["kind"], item["source_name"]) == ("paper", "arXiv")
    assert item["url"] == "https://arxiv.org/abs/2506.05176"


def test_every_example_item_links_to_its_own_page():
    for item in search_client._mock_items():
        assert item.id.startswith(f"{item.source}:") and item.url.startswith("https://")
        if item.source == "arxiv":
            assert item.url == f"https://arxiv.org/abs/{item.id.removeprefix('arxiv:')}"


def test_an_announcement_can_be_saved_and_voted_on(fake_accounts):
    assert client.put(f"/saved/{NEWS}").status_code == 204
    assert [i["id"] for i in client.get("/saved").json()["items"]] == [NEWS]
    assert client.post("/feedback", json={"item_id": NEWS, "vote": "up"}).json() == {"saved": True}
    assert fake_accounts["dev-user", NEWS] == "up"
    assert client.get(f"/items/{NEWS}").json()["vote"] == "up"


def test_the_front_page_counts_each_source():
    client.post("/profile", json={"interests": "retrieval"})
    page = client.get("/digest", params={"source": "openai"}).json()
    assert [c["id"] for c in page["relevant"]] == [NEWS]
    assert {"id": "openai", "name": "OpenAI", "count": 1} in page["sources"]


def test_the_email_names_an_announcement_by_its_source_not_arxiv():
    paper, news = search_client.get_items([PAPER, NEWS])
    html = app_routes.templates.get_template("weekly_email.html").render(
        sections=[("Relevant to you", [paper, news])], app_url="https://rumi.example"
    )
    assert "arXiv cs.CL, 2506.05176" in html  # as before
    assert "OpenAI announcement" in html
    assert f"https://rumi.example/items/{NEWS}" in html
    assert html.count("arXiv") == 1


def test_a_live_announcement_has_no_category_or_authors():
    row = {"item_id": NEWS, "kind": "announcement", "source": "openai",
           "url": "https://openai.com/index/x/", "title": "News", "abstract": "A lead.",
           "published_at": datetime(2026, 12, 1, tzinfo=UTC), "details": {},
           "day": date(2026, 12, 1), "figures": []}  # fmt: skip
    item = search_client._to_item(row)
    assert (item.kind, item.category, item.authors, item.source_name) == (
        "announcement", "", [], "OpenAI")  # fmt: skip
    assert item.submitted_date == "2026-12-01"
    typed = search_client._to_item(row | {"details": {"type": "release"}})
    assert typed.type == "release"  # from its source step's details
    assert search_client._to_item(row | {"kind": "paper", "details": {"type": "x"}}).type is None


def test_an_unknown_source_shows_as_its_own_name():
    item = search_client.get_items([NEWS])[0].model_copy(update={"source": "deepmind"})
    assert item.source_name == "deepmind"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "data:text/html,x", "//evil.example", ""])
def test_an_item_links_only_to_a_web_page(url):
    fields = search_client.get_items([NEWS])[0].model_dump(exclude={"source_name"})
    with pytest.raises(ValidationError):
        Item(**(fields | {"url": url}))
