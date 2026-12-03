"""Whole runs with every raw file already on disk, so they make no request, or with a fake arXiv."""

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import main
import pytest
from rumi_common.jsonl import read_jsonl
from rumi_common.schemas import Item

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def saved_day(tmp_path, monkeypatch):
    """What an earlier run saved for 2026-10-09: the listing page and both papers' HTML."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ARXIV_CONTACT_EMAIL", "test@example.edu")

    def no_network(self, url, params=None):
        raise AssertionError(f"unexpected request to {url}")

    monkeypatch.setattr(main.ArxivClient, "get", no_network)
    raw = tmp_path / "raw" / "arxiv" / "2026-10-09"
    (raw / "listing").mkdir(parents=True)
    shutil.copy(FIXTURES / "listing.xml", raw / "listing" / "cs.CL_00000.xml")
    (raw / "html").mkdir()
    for arxiv_id in ["2610.13912", "2610.13910"]:
        shutil.copy(FIXTURES / "page.html", raw / "html" / f"{arxiv_id}.html")
    return tmp_path


def test_a_run_from_saved_files_writes_items_and_a_manifest(saved_day):
    main.run_day(date(2026, 10, 9), ["cs.CL"])

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912", "arxiv:2610.13910"]
    assert all(i.details.fulltext_format == "html" for i in items)
    assert all(i.details.license == "CC BY 4.0" for i in items)
    (manifest,) = saved_day.glob("manifests/ingest_papers/*.json")
    outputs = [o["path"] for o in json.loads(manifest.read_text())["outputs"]]
    assert outputs == ["raw/arxiv/2026-10-09", "normalized/items/arxiv/2026-10-09.jsonl"]
    assert all(i.run_id == manifest.stem for i in items)


def test_max_papers_keeps_the_newest(saved_day):
    main.run_day(date(2026, 10, 9), ["cs.CL"], max_papers=1)

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912"]  # the listing's first (newest)


def test_max_papers_keeps_the_newest_across_categories(saved_day):
    """The cut is made on all categories together, not on the first category's listing."""
    # A cs.LG listing whose first paper (18:10) is newer than both cs.CL papers (17:50).
    listing = (FIXTURES / "listing.xml").read_text()
    for old, new in [
        ('term="cs.CL"', 'term="cs.LG"'),
        ("2610.13912", "2610.13999"),
        ("17:50:30Z", "18:10:00Z"),
        ("2610.13910", "2610.13998"),
        ("17:50:03Z", "16:00:00Z"),
    ]:
        listing = listing.replace(old, new)
    raw = saved_day / "raw" / "arxiv" / "2026-10-09"
    (raw / "listing" / "cs.LG_00000.xml").write_text(listing)
    shutil.copy(FIXTURES / "page.html", raw / "html" / "2610.13999.html")

    main.run_day(date(2026, 10, 9), ["cs.CL", "cs.LG"], max_papers=2)

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13999", "arxiv:2610.13912"]


# Editions: the feed of the batch announced on the evening of 10/08 (00:00 Eastern on 10/09),
# which belongs to the edition of 10/09.
EDITION = date(2026, 10, 9)


@pytest.fixture
def editions(monkeypatch):
    """The daily run's kind of day (rumi_common/days.py)."""
    monkeypatch.setenv("RUMI_DAY_KIND", "edition")


@pytest.fixture
def saved_edition(saved_day, editions):
    """What an earlier run of the edition saved: the feed, the API's answer for its two papers
    (the same two as the listing fixture) and both papers' HTML."""
    raw = saved_day / "raw" / "arxiv" / "2026-10-09"
    shutil.copy(FIXTURES / "feed.xml", raw / "feed.xml")
    shutil.copy(FIXTURES / "listing.xml", raw / "listing" / "ids_00000.xml")
    (raw / "listing" / "cs.CL_00000.xml").unlink()
    return saved_day


def test_an_edition_from_saved_files_takes_its_new_and_cross_listed_papers(saved_edition):
    main.run_day(EDITION, ["cs.CL"])

    items = read_jsonl(saved_edition / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912", "arxiv:2610.13910"]
    (manifest,) = saved_edition.glob("manifests/ingest_papers/*.json")
    params = json.loads(manifest.read_text())["params"]
    assert params["day_kind"] == "edition" and params["announced"] == "2026-10-09T00:00:00-04:00"
    assert params["feed_papers"] == 2 and params["already_taken"] == 0


def test_a_paper_in_an_earlier_edition_is_not_taken_again(saved_edition, monkeypatch):
    earlier = saved_edition / "normalized/items/arxiv/2026-10-02.jsonl"
    earlier.parent.mkdir(parents=True)
    earlier.write_text(_item_line("arxiv:2610.13910"))
    monkeypatch.setattr(
        main, "download_by_id", lambda client, ids, out, refresh: (_papers(ids), set())
    )

    main.run_day(EDITION, ["cs.CL"])

    items = read_jsonl(saved_edition / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912"]


class FakeFeed:
    """arXiv answering the feed with `feed`; any other request fails."""

    def __init__(self, feed: bytes) -> None:
        self.feed, self.asked = feed, 0

    def get(self, url, params=None):
        assert url.startswith("https://rss.arxiv.org/rss/"), f"unexpected request to {url}"
        self.asked += 1
        return httpx.Response(200, content=self.feed, request=httpx.Request("GET", url))


def test_an_edition_with_no_new_batch_is_empty(saved_day, editions, monkeypatch):
    """Saturday's run: the feed still holds Friday's batch (announced Thursday evening)."""
    arxiv = FakeFeed((FIXTURES / "feed.xml").read_bytes())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    main.run_day(date(2026, 10, 10), ["cs.CL"])

    assert (saved_day / "normalized/items/arxiv/2026-10-10.jsonl").read_text() == ""
    assert (saved_day / "raw/arxiv/2026-10-10/feed.xml").exists()  # why it is empty
    main.run_day(date(2026, 10, 10), ["cs.CL"])
    assert arxiv.asked == 1  # a weekend edition's saved feed is final: not asked again


def test_a_weekday_edition_whose_batch_is_not_in_the_feed_yet_fails(
    saved_day, editions, monkeypatch
):
    """Monday's run before arXiv rebuilt its feed: it still holds Friday's batch."""
    arxiv = FakeFeed((FIXTURES / "feed.xml").read_bytes())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    with pytest.raises(SystemExit, match="no batch for the edition of 2026-10-12"):
        main.run_day(date(2026, 10, 12), ["cs.CL"])
    assert not (saved_day / "normalized/items/arxiv/2026-10-12.jsonl").exists()


def test_a_weekend_feed_without_a_date_is_an_empty_edition(saved_day, editions, monkeypatch):
    feed = (FIXTURES / "feed.xml").read_text()
    feed = feed.replace(
        "    <pubDate>Fri, 09 Oct 2026 00:00:00 -0400</pubDate>\n    <skip", "    <skip"
    )
    assert "pubDate" not in feed.split("<item>")[0]  # the channel has no date
    arxiv = FakeFeed(feed.encode())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    main.run_day(date(2026, 10, 11), ["cs.CL"])  # a Sunday

    assert (saved_day / "normalized/items/arxiv/2026-10-11.jsonl").read_text() == ""


def test_a_past_edition_without_its_saved_feed_fails(saved_day, editions, monkeypatch):
    """The feed has moved on to the 10/09 batch: the 10/08 edition can't be listed from it."""
    arxiv = FakeFeed((FIXTURES / "feed.xml").read_bytes())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    with pytest.raises(SystemExit, match="after the edition of 2026-10-08"):
        main.run_day(date(2026, 10, 8), ["cs.CL"])
    assert not (saved_day / "normalized/items/arxiv/2026-10-08.jsonl").exists()
    assert not (saved_day / "raw/arxiv/2026-10-08/feed.xml").exists()


def _papers(ids: list[str]) -> list[dict]:
    """The listing fixture's papers with these versioned ids."""
    from normalize import parse_listing

    _, papers = parse_listing((FIXTURES / "listing.xml").read_bytes())
    return [p for p in papers if f"{p['id']}v{p['version']}" in ids]


def _item_line(item_id: str) -> str:
    """One Item, as an earlier edition's file holds it."""
    from normalize import to_item

    paper = {"id": item_id.split(":")[1], "version": 1, "title": "T", "abstract": "A",
             "authors": ["X"], "primary_category": "cs.CL", "categories": ["cs.CL"],
             "published": "2026-10-01T00:00:00Z", "updated": "2026-10-01T00:00:00Z"}  # fmt: skip
    return to_item(paper, None, None, "run", datetime.now(UTC)).model_dump_json() + "\n"


def test_a_weekday_feed_listing_no_new_paper_fails_and_is_not_kept(
    saved_day, editions, monkeypatch
):
    feed = (
        (FIXTURES / "feed.xml")
        .read_text()
        .replace(">new<", ">replace<")
        .replace(">cross<", ">replace<")
    )
    arxiv = FakeFeed(feed.encode())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    with pytest.raises(SystemExit, match="lists no new paper"):
        main.run_day(EDITION, ["cs.CL"])
    assert not (saved_day / "raw/arxiv/2026-10-09/feed.xml").exists()  # asked again next time


def test_a_past_weekend_edition_is_empty_whatever_the_feed_holds_now(
    saved_day, editions, monkeypatch
):
    """Re-running Saturday 10/03 once the feed has moved on: still empty, not an error."""
    arxiv = FakeFeed((FIXTURES / "feed.xml").read_bytes())  # the batch of 10/09
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    main.run_day(date(2026, 10, 3), ["cs.CL"])

    assert (saved_day / "normalized/items/arxiv/2026-10-03.jsonl").read_text() == ""
    assert not (saved_day / "raw/arxiv/2026-10-03/feed.xml").exists()  # not that edition's feed


def test_a_weekend_edition_reuses_its_saved_feed(saved_day, editions, monkeypatch):
    raw = saved_day / "raw/arxiv/2026-10-10"
    raw.mkdir(parents=True)
    shutil.copy(FIXTURES / "feed.xml", raw / "feed.xml")  # Saturday's run saved Friday's feed

    main.run_day(date(2026, 10, 10), ["cs.CL"])

    assert (saved_day / "normalized/items/arxiv/2026-10-10.jsonl").read_text() == ""


def test_an_edition_fails_when_the_api_misses_more_than_a_few_papers(
    saved_day, editions, monkeypatch
):
    arxiv = FakeFeed((FIXTURES / "feed.xml").read_bytes())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))
    missing = {f"2610.0000{n}v1" for n in range(main.MAX_MISSING + 1)}
    monkeypatch.setattr(main, "download_by_id", lambda client, ids, out, refresh: ([], missing))

    with pytest.raises(SystemExit, match="did not return 6"):
        main.run_day(EDITION, ["cs.CL"])
    assert not (saved_day / "normalized/items/arxiv/2026-10-09.jsonl").exists()


def test_main_reads_the_day_and_the_cap_from_the_environment(monkeypatch):
    seen = {}
    monkeypatch.setenv("RUMI_DAY", "2026-10-09")
    monkeypatch.setenv("RUMI_MAX_PAPERS", "20")
    monkeypatch.setattr(main, "run_day", lambda *args: seen.update(args=args))
    main.main(["--categories", "cs.CL", "--refresh-listing"])
    assert seen["args"] == (date(2026, 10, 9), ["cs.CL"], 20, True)


def test_a_weekend_feed_dated_that_day_with_no_paper_is_an_empty_edition(
    saved_day, editions, monkeypatch
):
    """Saturday's feed may carry Saturday's date and no item (arXiv skips Saturday and Sunday):
    an empty edition, not a failure. Its real shape is unobserved until Saturday 12/05."""
    feed = (FIXTURES / "feed.xml").read_text()
    feed = (
        feed.split("<item>")[0].replace("Fri, 09 Oct 2026", "Sat, 10 Oct 2026") + "</channel></rss>"
    )
    arxiv = FakeFeed(feed.encode())
    monkeypatch.setattr(main.ArxivClient, "get", lambda self, url, params=None: arxiv.get(url))

    main.run_day(date(2026, 10, 10), ["cs.CL"])

    assert (saved_day / "normalized/items/arxiv/2026-10-10.jsonl").read_text() == ""
    assert (saved_day / "raw/arxiv/2026-10-10/feed.xml").exists()
