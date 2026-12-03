"""Which papers a post is about, whatever site it comes from (a Hacker News story, a blog post),
tried in this order:

1. url: the post links to the paper's page (arXiv, alphaXiv or Hugging Face).
2. id_in_text: its title or text names the paper's arXiv id, e.g. "arXiv:2610.13252".
3. title: its title matches one of our papers' titles (rapidfuzz ratio >= 95).

The first two are certain (confidence 1). A title match has the similarity as its confidence
and needs a title of 5 words or more: short titles ("Scaling Laws") match unrelated papers.

Papers are named by their item id ("arxiv:2610.13252"), as everywhere in the data folder.
"""

import html
import re
from collections.abc import Iterable
from datetime import date, timedelta

from rapidfuzz import fuzz

from rumi_common import paths
from rumi_common.jsonl import read_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Item

# The sources whose items are papers: add one here when a second paper source is ingested.
PAPER_SOURCES = ["arxiv"]

# A new-style arXiv id, without its version: 2610.13252 (since 2015, 5 digits after the dot).
ARXIV_ID = r"\d{4}\.\d{4,5}"
# The paper pages we recognize, e.g. arxiv.org/abs/2610.13252v2, arxiv.org/pdf/2610.13252.pdf,
# alphaxiv.org/overview/2610.13252, huggingface.co/papers/2610.13252.
PAPER_URL = re.compile(
    r"(?:arxiv\.org/(?:abs|pdf|html)|alphaxiv\.org/(?:abs|overview|pdf)|huggingface\.co/papers)"
    rf"/({ARXIV_ID})(?:v\d+)?",
    re.IGNORECASE,
)
# An id written out: "arXiv:2610.13252", or a bare id when it is one of our papers.
NAMED_ID = re.compile(rf"arxiv:\s*({ARXIV_ID})", re.IGNORECASE)
BARE_ID = re.compile(rf"(?<![\d.])({ARXIV_ID})(?:v\d+)?(?![\d])")

MIN_SIMILARITY = 95
MIN_TITLE_WORDS = 5


def paper_ids_in_urls(*texts: str | None) -> set[str]:
    """The papers whose pages are linked in these texts (a post's URL, its text)."""
    return {f"arxiv:{m.group(1)}" for text in texts for m in PAPER_URL.finditer(text or "")}


def paper_ids_in_text(text: str, known: set[str]) -> set[str]:
    """The papers named in the text: written as "arXiv:<id>", or as a bare id if it is a paper
    we have (a bare number like 2610.13252 could be anything else)."""
    named = {f"arxiv:{m.group(1)}" for m in NAMED_ID.finditer(text)}
    bare = {f"arxiv:{m.group(1)}" for m in BARE_ID.finditer(text)} & known
    return named | bare


def normalize_title(title: str) -> str:
    """Lowercase words only: no LaTeX ($...$), no brackets ([pdf], (2026)), no punctuation, so a
    post's title and its paper's title compare equal."""
    title = re.sub(r"\$[^$]*\$|\[[^\]]*\]|\([^)]*\)", " ", title)
    return " ".join(re.sub(r"[^\w\s]", " ", title.lower()).split())


def plain_text(text_html: str | None) -> str:
    """A post's text as plain text, when its site gives it as HTML."""
    return html.unescape(re.sub(r"<[^>]+>", " ", text_html or ""))


def link_post(
    title: str, text: str, urls: Iterable[str | None], papers: dict[str, str]
) -> list[tuple[str, str, float]]:
    """The papers this post is about, as (item id, method, confidence), best method first.

    title, text: the post's title and its own text, both plain. A prefix its site adds to titles
        ("Show HN:") should be removed first.
    urls: where a link to a paper's page may be: the post's URL, and its text as the site gives
        it (HTML keeps the links).
    papers: our papers' item ids and titles (recent_papers). A url or id_in_text link can name a
        paper we don't have (another day, another field); a title link can only find one of ours.
    """
    found: dict[str, tuple[str, float]] = {}
    for item_id in paper_ids_in_urls(*urls):
        found[item_id] = ("url", 1.0)
    for item_id in paper_ids_in_text(f"{title} {text}", set(papers)):
        found.setdefault(item_id, ("id_in_text", 1.0))
    title = normalize_title(title)
    if len(title.split()) >= MIN_TITLE_WORDS:
        for item_id, paper_title in papers.items():
            similarity = fuzz.ratio(title, normalize_title(paper_title))
            if similarity >= MIN_SIMILARITY and item_id not in found:
                found[item_id] = ("title", round(similarity / 100, 3))
    return [(item_id, method, confidence) for item_id, (method, confidence) in found.items()]


def recent_papers(day: date, days_back: int, run: Run) -> dict[str, str]:
    """The item ids and titles of the papers ingested for <day> and the days_back days before
    it: a paper is discussed in the days after it comes out. The files read become inputs of
    the run's manifest."""
    papers = {}
    for back in range(days_back + 1):
        for source in PAPER_SOURCES:
            items_file = paths.items_file(source, day - timedelta(days=back))
            if items_file.exists():
                run.add_input(items_file)
                for item in read_jsonl(items_file, Item):
                    papers[item.item_id] = item.title
    return papers
