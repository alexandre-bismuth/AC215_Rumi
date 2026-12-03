"""normalize.py on saved files: no network."""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from pathlib import Path

import pytest
from normalize import license_of, parse_entry, parse_feed, parse_listing, to_item

FIXTURES = Path(__file__).parent / "fixtures"
ERROR_FEED = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
  <opensearch:totalResults>1</opensearch:totalResults>
  <entry><id>http://arxiv.org/api/errors#incorrect_id_format_for_1234</id><title>Error</title>
    <summary>incorrect id format for 1234</summary></entry>
</feed>"""


def test_parse_listing_reads_total_and_entries():
    total, papers = parse_listing((FIXTURES / "listing.xml").read_bytes())
    assert total == 2
    assert [p["id"] for p in papers] == ["2610.13912", "2610.13910"]


def test_parse_entry_splits_id_and_version():
    _, papers = parse_listing((FIXTURES / "listing.xml").read_bytes())
    p = papers[0]
    assert p["id"] == "2610.13912" and p["version"] == 1
    assert p["title"].startswith("RSI-Anything")
    assert "\n" not in p["abstract"]  # whitespace collapsed
    assert p["authors"][0] == "Taoyong Cui"
    assert p["primary_category"] == "cs.CL" and p["categories"][0] == "cs.CL"
    assert p["published"] == "2026-10-09T17:50:30Z"


def test_parse_entry_fails_clearly_on_missing_tag():
    entry = ET.fromstring(
        '<entry xmlns="http://www.w3.org/2005/Atom"><id>http://arxiv.org/abs/1v1</id></entry>'
    )
    with pytest.raises(ValueError, match="missing <atom:title>"):
        parse_entry(entry)


def test_license_of_reads_page_header():
    assert license_of((FIXTURES / "page.html").read_bytes()) == "CC BY 4.0"
    assert license_of(b"<html><body>no header</body></html>") is None


def test_to_item_builds_a_valid_item():
    _, papers = parse_listing((FIXTURES / "listing.xml").read_bytes())
    now = datetime(2026, 10, 14, tzinfo=UTC)
    item = to_item(papers[0], "html", "CC BY 4.0", "ingest_papers-test", now)
    assert item.item_id == "arxiv:2610.13912"  # source prefix, no version
    assert item.kind == "paper" and item.source == "arxiv"
    assert item.url == "https://arxiv.org/abs/2610.13912"
    assert item.published_at == datetime(2026, 10, 9, 17, 50, 30, tzinfo=UTC)
    assert item.details.version == 1
    assert item.details.license == "CC BY 4.0"


def test_to_item_without_full_text():
    _, papers = parse_listing((FIXTURES / "listing.xml").read_bytes())
    item = to_item(papers[0], None, None, "ingest_papers-test", datetime.now(UTC))
    assert item.details.fulltext_format is None


def test_an_error_feed_raises_with_arxivs_message():
    with pytest.raises(ValueError, match="arXiv API error: incorrect id format"):
        parse_listing(ERROR_FEED)


def test_parse_feed_keeps_new_and_cross_listed_papers_only():
    announced, ids = parse_feed((FIXTURES / "feed.xml").read_bytes())
    assert announced == datetime(2026, 10, 9, 4, 0, tzinfo=UTC)  # midnight Eastern (EDT)
    assert ids == ["2610.13912v1", "2610.13910v1"]  # not the replace and replace-cross ones


def test_a_feed_dated_minus_0000_is_read_as_utc():
    feed = (
        (FIXTURES / "feed.xml")
        .read_bytes()
        .replace(
            b"<pubDate>Fri, 09 Oct 2026 00:00:00 -0400</pubDate>\n    <skip",
            b"<pubDate>Fri, 09 Oct 2026 04:00:00 -0000</pubDate>\n    <skip",
        )
    )
    announced, _ = parse_feed(feed)
    assert announced == datetime(2026, 10, 9, 4, 0, tzinfo=UTC)
