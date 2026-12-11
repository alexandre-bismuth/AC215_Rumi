"""download.py parts that need no network."""

from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from download import (
    download_by_id,
    download_fulltext,
    download_listing,
    fetch_feed,
    is_arxiv_html,
    versioned,
)
from test_normalize import ERROR_FEED

FIXTURES = Path(__file__).parent / "fixtures"
DAY_10_09 = (datetime(2026, 10, 9, tzinfo=UTC), datetime(2026, 10, 10, tzinfo=UTC))


class NoHtmlArxiv:
    """Answers like arXiv for a paper without an HTML version; records the URLs asked."""

    def __init__(self) -> None:
        self.urls = []

    def get(self, url, params=None):
        self.urls.append(url)
        if "/html/" in url:
            return httpx.Response(404)
        return httpx.Response(200, content=b"%PDF-1.7 a paper")


def test_full_text_comes_from_export_arxiv_org_html_first_then_pdf(tmp_path):
    client = NoHtmlArxiv()
    assert download_fulltext(client, {"id": "2610.00001", "version": 2}, tmp_path) == "pdf"
    assert client.urls == [
        "https://export.arxiv.org/html/2610.00001v2",  # the version the listing reported
        "https://export.arxiv.org/pdf/2610.00001v2",
    ]
    assert (tmp_path / "pdf" / "2610.00001.pdf").read_bytes().startswith(b"%PDF")


class HtmlAlways429(NoHtmlArxiv):
    """Like export.arxiv.org for some papers without HTML: 429 until the client gives up."""

    def get(self, url, params=None):
        if "/html/" in url:
            self.urls.append(url)
            raise RuntimeError(f"Giving up on {url} after 3 attempts")
        return super().get(url, params)


def test_html_that_keeps_failing_falls_back_to_the_pdf(tmp_path):
    client = HtmlAlways429()
    assert download_fulltext(client, {"id": "2610.00001", "version": 1}, tmp_path) == "pdf"
    assert client.urls[-1] == "https://export.arxiv.org/pdf/2610.00001v1"


class HtmlArxiv(NoHtmlArxiv):
    """Answers like arXiv for a paper with an HTML version (most papers)."""

    def get(self, url, params=None):
        self.urls.append(url)
        return httpx.Response(200, content=(FIXTURES / "page.html").read_bytes())


def test_a_paper_with_html_is_saved_as_html_and_its_pdf_never_asked(tmp_path):
    client = HtmlArxiv()
    paper = {"id": "2610.00001", "version": 3}
    assert download_fulltext(client, paper, tmp_path) == "html"
    assert client.urls == ["https://export.arxiv.org/html/2610.00001v3"]
    assert (tmp_path / "html" / "2610.00001.html").read_bytes() == (
        FIXTURES / "page.html"
    ).read_bytes()
    assert download_fulltext(client, paper, tmp_path) == "html"  # a re-run reuses the file
    assert len(client.urls) == 1


def test_a_saved_pdf_is_reused_without_asking_arxiv(tmp_path):
    client = NoHtmlArxiv()
    paper = {"id": "2610.00001", "version": 1}
    download_fulltext(client, paper, tmp_path)
    asked = len(client.urls)
    assert download_fulltext(client, paper, tmp_path) == "pdf"
    assert len(client.urls) == asked


def test_is_arxiv_html():
    assert is_arxiv_html((FIXTURES / "page.html").read_bytes())
    assert not is_arxiv_html(b"<html><body>Conversion failed</body></html>")


class Listing:
    """Answers the listing request with `content` (an arXiv feed)."""

    def __init__(self, content: bytes) -> None:
        self.content = content

    def get(self, url, params=None):
        return httpx.Response(400 if b"api/errors" in self.content else 200, content=self.content)


def test_a_listing_is_kept_only_once_it_parses(tmp_path):
    with pytest.raises(ValueError, match="arXiv API error"):
        download_listing(Listing(ERROR_FEED), "cs.CL", DAY_10_09, tmp_path, refresh=False)
    assert list(tmp_path.iterdir()) == []  # nothing saved: the next run asks again
    listing = (FIXTURES / "listing.xml").read_bytes()
    papers = download_listing(Listing(listing), "cs.CL", DAY_10_09, tmp_path, False)
    assert len(papers) == 2
    assert (tmp_path / "cs.CL_00000.xml").read_bytes() == listing


def test_a_paper_is_saved_whole(tmp_path):
    client = NoHtmlArxiv()
    download_fulltext(client, {"id": "2610.00001", "version": 1}, tmp_path)
    assert [p.name for p in (tmp_path / "pdf").iterdir()] == ["2610.00001.pdf"]  # no temp file


class ById:
    """Answers the API by id from the saved listing (two papers); records the ids asked."""

    def __init__(self) -> None:
        self.asked = []

    def get(self, url, params=None):
        self.asked.append(params["id_list"])
        return httpx.Response(200, content=(FIXTURES / "listing.xml").read_bytes())


def test_papers_by_id_are_saved_then_reused(tmp_path):
    client = ById()
    ids = ["2610.13912v1", "2610.13910v1"]
    papers, missing = download_by_id(client, ids, tmp_path, refresh=False)
    assert [versioned(p) for p in papers] == ids and missing == set()
    assert client.asked == ["2610.13912v1,2610.13910v1"]
    download_by_id(client, ids, tmp_path, refresh=False)
    assert len(client.asked) == 1  # the saved answer holds both papers: not asked again


def test_a_saved_answer_for_other_papers_is_asked_again(tmp_path, caplog):
    client = ById()
    download_by_id(client, ["2610.13912v1", "2610.13910v1"], tmp_path, refresh=False)
    # The edition now lists a third paper, which the API doesn't return: logged, not fatal.
    papers, missing = download_by_id(
        client, ["2610.13912v1", "2610.13910v1", "2610.00003v1"], tmp_path, refresh=False
    )
    assert len(client.asked) == 2 and len(papers) == 2 and missing == {"2610.00003v1"}
    assert "did not return 1 papers: ['2610.00003v1']" in caplog.text


def test_the_feed_is_read_from_rss_arxiv_org():
    class Feed:
        def get(self, url, params=None):
            self.url = url
            return httpx.Response(200, content=b"<rss/>", request=httpx.Request("GET", url))

    client = Feed()
    assert fetch_feed(client, ["cs.CL", "cs.LG"]) == b"<rss/>"
    assert client.url == "https://rss.arxiv.org/rss/cs.CL+cs.LG"


def test_a_utc_day_is_asked_as_the_api_s_minutes_both_included(tmp_path):
    """The same query as before days.py: a UTC day is [YYYYMMDD0000 TO YYYYMMDD2359]."""

    class Asked(Listing):
        def get(self, url, params=None):
            self.query = params["search_query"]
            return super().get(url, params)

    client = Asked((FIXTURES / "listing.xml").read_bytes())
    download_listing(client, "cs.CL", DAY_10_09, tmp_path, refresh=False)
    assert client.query == "cat:cs.CL AND submittedDate:[202610090000 TO 202610092359]"
