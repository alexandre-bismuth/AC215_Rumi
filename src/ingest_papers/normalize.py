"""Parse arXiv's raw responses into normalized Items (one shared record type for all sources).

Pure functions on bytes already on disk: no network, so they are unit-tested
on saved files (tests/) and can be re-run without re-downloading.
"""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup
from rumi_common.schemas import Item, PaperDetails

# XML namespaces of the arXiv API's Atom feed.
NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "arxiv": "http://arxiv.org/schemas/atom",
    "opensearch": "http://a9.com/-/spec/opensearch/1.1/",
}


def required(element: ET.Element | None, what: str) -> ET.Element:
    """Fail with a clear message if a tag we rely on is missing."""
    if element is None:
        raise ValueError(f"arXiv entry is missing {what}")
    return element


def parse_listing(xml_bytes: bytes) -> tuple[int, list[dict]]:
    """Return (total results for the query, papers on this page)."""
    root = ET.fromstring(xml_bytes)
    # arXiv reports a bad query as a feed with one entry whose id is .../api/errors#...
    for entry in root.findall("atom:entry", NS):
        if "/api/errors" in entry.findtext("atom:id", "", NS):
            raise ValueError(f"arXiv API error: {entry.findtext('atom:summary', '', NS).strip()}")
    total = int(
        required(root.find("opensearch:totalResults", NS), "<opensearch:totalResults>").text or 0
    )
    return total, [parse_entry(e) for e in root.findall("atom:entry", NS)]


# What the nightly feed lists: new papers, papers newly cross-listed into our categories, and
# new versions of earlier papers (replace, replace-cross), which we ignore.
EDITION_TYPES = {"new", "cross"}


def parse_feed(xml_bytes: bytes) -> tuple[datetime | None, list[str]]:
    """Return (when the feed's batch was announced, its new and cross-listed papers).

    Papers are versioned ids ("2612.02458v1"), as in the feed's <guid>. The batch's time is the
    channel's <pubDate>, midnight Eastern on the day after the announcement; None if the feed
    has none (a feed with no batch may lack it).
    """
    channel = required(ET.fromstring(xml_bytes).find("channel"), "<channel>")
    pub_date = channel.findtext("pubDate")
    announced = parsedate_to_datetime(pub_date) if pub_date else None
    if announced and announced.tzinfo is None:
        # "-0000" (RFC 2822: UTC, local zone unknown) gives a time without a zone.
        announced = announced.replace(tzinfo=UTC)
    ids = []
    for item in channel.findall("item"):
        if item.findtext("arxiv:announce_type", "", NS) in EDITION_TYPES:
            # <guid> looks like oai:arXiv.org:2612.02458v1
            ids.append(required(item.find("guid"), "<guid>").text.rsplit(":", 1)[1])
    return announced, ids


def parse_entry(entry: ET.Element) -> dict:
    """Turn one Atom <entry> into a plain dict."""

    def text(tag: str) -> str:
        return required(entry.find(tag, NS), f"<{tag}>").text or ""

    def clean(s: str) -> str:
        # Titles and abstracts contain line breaks and repeated spaces.
        return " ".join(s.split())

    # <id> looks like http://arxiv.org/abs/2410.01234v2 -> "2410.01234" and version 2.
    id_with_version = text("atom:id").split("/abs/")[1]
    arxiv_id, version = id_with_version.rsplit("v", 1)

    return {
        "id": arxiv_id,
        "version": int(version),
        "title": clean(text("atom:title")),
        "abstract": clean(text("atom:summary")),
        "authors": [a.findtext("atom:name", "", NS) for a in entry.findall("atom:author", NS)],
        "primary_category": required(
            entry.find("arxiv:primary_category", NS), "<arxiv:primary_category>"
        ).get("term"),
        # The primary category comes first, then cross-lists.
        "categories": [c.get("term") for c in entry.findall("atom:category", NS)],
        # <published> is the date of version 1; <updated> is the date of this version.
        "published": text("atom:published"),
        "updated": text("atom:updated"),
    }


def license_of(html: bytes) -> str | None:
    """The license arXiv shows in the HTML page header, e.g. 'CC BY 4.0'.

    The API returns no license, but every arXiv HTML page links to it with
    id="license-tr" (18/18 pages in our first sample).
    """
    link = BeautifulSoup(html, "lxml").find(id="license-tr")
    if link is None:
        return None
    return link.get_text(strip=True).removeprefix("License:").strip()


def to_item(
    paper: dict,
    fulltext_format: str | None,
    license_: str | None,
    run_id: str,
    ingested_at: datetime,
) -> Item:
    """Build one Item. The shared schema checks every field, so a mistake fails here."""
    return Item(
        item_id=f"arxiv:{paper['id']}",  # source prefix, no version: never changes
        kind="paper",
        source="arxiv",
        title=paper["title"],
        text=paper["abstract"],  # the full text goes to chunks (process_papers)
        url=f"https://arxiv.org/abs/{paper['id']}",
        published_at=paper["published"],  # ISO text; the schema parses it into a datetime
        ingested_at=ingested_at,
        run_id=run_id,
        details=PaperDetails(
            authors=paper["authors"],
            categories=paper["categories"],
            primary_category=paper["primary_category"],
            version=paper["version"],
            updated_at=paper["updated"],
            fulltext_format=fulltext_format,  # "html", "pdf", or None when neither was found
            license=license_,  # None for PDF-only papers until we query OAI-PMH
        ),
    )
