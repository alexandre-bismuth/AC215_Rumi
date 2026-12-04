from datetime import UTC, datetime

import extract
import feeds
import pytest
from fake import PARAGRAPH, page, rss, sitemap

DAY = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)


def test_rss_entries_read_titles_dates_categories_and_bodies():
    xml = rss([
        {"url": "https://lab.example.test/a", "title": "Lab&amp;#8217;s model", "date": DAY,
         "categories": ["Research", "Product"], "description": "<p>A <b>new</b> model.</p>",
         "body": "<p>The post.</p>"},
        {"url": "https://lab.example.test/b", "title": "No body", "date": DAY},
    ])  # fmt: skip
    a, b = feeds.rss_entries(xml.encode())
    assert a.title == "Lab’s model"  # escaped twice by the feed, read once more
    assert a.published_at == DAY and a.categories == ["Research", "Product"]
    assert a.description == "A new model." and a.body_html == "<p>The post.</p>"
    assert b.description == "" and b.body_html is None


def test_rss_entries_skip_items_without_an_address_or_a_date():
    xml = b"<rss><channel><item><title>T</title><pubDate>Wed, 02 Dec 2026 00:00:00 GMT</pubDate>"
    xml += b"</item><item><title>T</title><link>https://x.example.test/</link></item>"
    xml += b"<item><title>T</title><link>https://x.example.test/</link><pubDate>soon</pubDate>"
    xml += b"</item></channel></rss>"
    assert feeds.rss_entries(xml) == []


def test_sitemap_urls_and_their_last_change():
    xml = sitemap([("https://lab.example.test/news/a", "2026-12-02T03:00:59.135Z")])
    assert feeds.sitemap_urls(xml.encode()) == [
        ("https://lab.example.test/news/a", datetime(2026, 12, 2, 3, 0, 59, 135000, tzinfo=UTC))
    ]


def test_page_entry_reads_the_date_title_and_category():
    meta = (
        '<meta property="og:title" content="A safety result"/>'
        '<meta property="article:published_time" content="2026-12-02T00:00:00.000Z"/>'
    )
    extra = "<dl><dt>Category</dt><dd><a href='/news/safeguards'>Safeguards</a></dd></dl>"
    entry = feeds.page_entry("https://lab.example.test/news/a", page("X", meta=meta, extra=extra))
    assert entry.title == "A safety result"
    assert entry.published_at == datetime(2026, 12, 2, tzinfo=UTC)
    assert entry.categories == ["Safeguards"]


def test_page_entry_reads_json_ld_and_refuses_a_page_without_a_date():
    ld = (
        '<script type="application/ld+json">{"datePublished": "2026-12-02T10:00:00+01:00"}</script>'
    )
    entry = feeds.page_entry("https://lab.example.test/a", page("Title", meta=ld))
    assert entry.published_at == datetime(2026, 12, 2, 9, 0, tzinfo=UTC)
    assert entry.title == "Title" and entry.categories == []  # the h1
    assert feeds.page_entry("https://lab.example.test/b", page("Title")) is None


def test_sections_keep_the_article_and_drop_menus_related_posts_and_the_title():
    parts = extract.sections(page("A model", paragraphs=3, headings=("Method", "Results")),
                             "A model")  # fmt: skip
    assert [s.path for s in parts] == [[], ["Method"], ["Results"]]
    text = " ".join(p for s in parts for p in s.paragraphs)
    assert "Home" not in text and "Another post" not in text and "©" not in text
    assert extract.body_chars(parts) == sum(len(p) for s in parts for p in s.paragraphs)


def test_subsections_list_items_once_and_repeated_quotes_once():
    html = (f"<article><h2>Results</h2><h3>Speed</h3><p>{PARAGRAPH}</p><ul><li><p>{PARAGRAPH}"
            f" one</p></li></ul><blockquote>{PARAGRAPH}</blockquote><h2>Limits</h2>"
            f"<p>{PARAGRAPH} two</p></article>")  # fmt: skip
    parts = extract.sections(html, "T", whole=True)
    assert [s.path for s in parts] == [["Results", "Speed"], ["Limits"]]
    assert parts[0].paragraphs == [PARAGRAPH, f"{PARAGRAPH} one"]


def test_an_end_heading_before_the_post_is_a_box_only():
    html = (
        f"<main><h1>T</h1><h2>Quick links</h2><p>Paper, code, share.</p>"
        f"<h2>Method</h2>{f'<p>{PARAGRAPH}</p>' * 3}<h2>Acknowledgements</h2>"
        f"<p>We thank our colleagues for their help with this long project, really.</p></main>"
    )
    parts = extract.sections(html, "T", whole=True)
    assert [s.path for s in parts] == [["Method"]]


def test_lead_is_the_feed_summary_else_the_first_sentences_of_the_post():
    parts = [
        extract.Section(
            [],
            [
                "By A. Author, Research Scientist, A Lab at a place far away",
                f"{PARAGRAPH} Second sentence here. Third one is here too.",
            ],
        )
    ]
    assert extract.lead("A short label", parts).startswith("We trained")  # the byline is skipped
    summary = "Our new model matches much larger ones at a tenth of their cost. It is open to all."
    assert extract.lead(summary, parts) == summary
    cut = "Our new model matches much larger ones at a tenth of their cost. It is open to [more"
    assert (
        extract.lead(cut, parts)
        == "Our new model matches much larger ones at a tenth of their cost."
    )
    assert len(extract.first_sentences("A sentence. " * 100)) <= extract.LEAD_CHARS


def test_an_error_page_is_not_a_feed_nor_a_sitemap():
    html = b"<html><body><p>Service unavailable</p></body></html>"
    assert not feeds.is_feed(html) and not feeds.is_sitemap(html)
    with pytest.raises(feeds.NotAFeed):
        feeds.rss_entries(html)
    with pytest.raises(feeds.NotAFeed):
        feeds.sitemap_urls(html)
    assert feeds.rss_entries(rss([]).encode()) == []  # an empty feed is a feed
