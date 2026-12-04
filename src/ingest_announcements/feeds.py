"""What the labs say about their posts: RSS feeds, a sitemap, and a post page's own metadata."""

import html
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup


@dataclass
class Entry:
    """One post, as the lab's feed (or its page) describes it."""

    url: str
    title: str
    published_at: datetime
    categories: list[str] = field(default_factory=list)
    description: str = ""  # the feed's own summary of the post, as text
    body_html: str | None = None  # the post itself, when the feed carries it


def text_of(fragment: str) -> str:
    """HTML (or text with entities) as plain text on one line."""
    return " ".join(BeautifulSoup(html.unescape(fragment), "lxml").get_text(" ").split())


def to_utc(moment: datetime) -> datetime:
    """A time with no zone is read as UTC."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


class NotAFeed(ValueError):
    """The answer is not a feed or a sitemap (an error page served with 200, say): the lab fails,
    rather than read as a day with no posts."""


def is_feed(xml: bytes) -> bool:
    soup = BeautifulSoup(xml, "xml")
    return bool(soup.find("rss") and soup.find("channel"))


def is_sitemap(xml: bytes) -> bool:
    return bool(BeautifulSoup(xml, "xml").find("urlset"))


def rss_entries(xml: bytes) -> list[Entry]:
    """The posts of an RSS 2.0 feed. A post without an address, a title or a date (or with one
    that doesn't parse) is skipped: it can't be dated or linked to. Raises NotAFeed."""
    if not is_feed(xml):
        raise NotAFeed("no <rss><channel>: not an RSS feed")
    entries = []
    for item in BeautifulSoup(xml, "xml").find_all("item"):
        link, title, date = item.find("link"), item.find("title"), item.find("pubDate")
        try:
            published = to_utc(parsedate_to_datetime(date.text.strip())) if date else None
        except ValueError:  # a date that doesn't parse: as if it had none
            published = None
        if not (link and link.text.strip() and title and published):
            continue
        description, body = item.find("description"), item.find("encoded")  # content:encoded
        entries.append(
            Entry(
                url=link.text.strip(),
                # Some feeds escape twice ("&amp;#8217;"): unescape what the parser left.
                title=" ".join(html.unescape(title.text).split()),
                published_at=published,
                categories=[c.text.strip() for c in item.find_all("category") if c.text.strip()],
                description=text_of(description.text) if description else "",
                body_html=body.text if body and body.text.strip() else None,
            )
        )
    return entries


def sitemap_urls(xml: bytes) -> list[tuple[str, datetime | None]]:
    """A sitemap's addresses with their last change, when it gives one. Raises NotAFeed."""
    if not is_sitemap(xml):
        raise NotAFeed("no <urlset>: not a sitemap")
    urls = []
    for url in BeautifulSoup(xml, "xml").find_all("url"):
        loc, lastmod = url.find("loc"), url.find("lastmod")
        if loc and loc.text.strip():
            try:
                changed = to_utc(datetime.fromisoformat(lastmod.text.strip())) if lastmod else None
            except ValueError:
                changed = None  # never read: a page is read only when it says it changed
            urls.append((loc.text.strip(), changed))
    return urls


def page_entry(url: str, page: bytes) -> Entry | None:
    """A post as its own page describes it, for a lab with no feed: the title, the publication
    date and the category it states. None when the page gives no date: a list of posts or a
    product page, not a post."""
    soup = BeautifulSoup(page, "lxml")
    published = _meta(soup, "article:published_time") or _json_ld_date(soup)
    title = _meta(soup, "og:title") or (soup.h1.get_text(" ", strip=True) if soup.h1 else "")
    if not published or not title:
        return None
    # "<dt>Category</dt><dd>Security</dd>", as Anthropic's posts say it.
    label = soup.find(lambda tag: tag.name in ("dt", "span", "div") and tag.string == "Category")
    value = label.find_next_sibling() if label else None
    return Entry(
        url=url,
        title=" ".join(title.split()),
        published_at=to_utc(datetime.fromisoformat(published)),
        categories=[value.get_text(strip=True)] if value else [],
    )


def _meta(soup: BeautifulSoup, prop: str) -> str:
    tag = soup.find("meta", attrs={"property": prop})
    return (tag.get("content") or "").strip() if tag else ""


def _json_ld_date(soup: BeautifulSoup) -> str:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        for node in data if isinstance(data, list) else [data]:
            if isinstance(node, dict) and node.get("datePublished"):
                return str(node["datePublished"])
    return ""
