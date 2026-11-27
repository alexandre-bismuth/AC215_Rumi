"""download.py parts that need no network."""

from datetime import date
from pathlib import Path

import httpx
import pytest
from download import download_fulltext, download_listing, is_arxiv_html
from test_normalize import ERROR_FEED

FIXTURES = Path(__file__).parent / "fixtures"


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
        download_listing(Listing(ERROR_FEED), "cs.CL", date(2026, 10, 9), tmp_path, refresh=False)
    assert list(tmp_path.iterdir()) == []  # nothing saved: the next run asks again
    listing = (FIXTURES / "listing.xml").read_bytes()
    papers = download_listing(Listing(listing), "cs.CL", date(2026, 10, 9), tmp_path, False)
    assert len(papers) == 2
    assert (tmp_path / "cs.CL_00000.xml").read_bytes() == listing


def test_a_paper_is_saved_whole(tmp_path):
    client = NoHtmlArxiv()
    download_fulltext(client, {"id": "2610.00001", "version": 1}, tmp_path)
    assert [p.name for p in (tmp_path / "pdf").iterdir()] == ["2610.00001.pdf"]  # no temp file
