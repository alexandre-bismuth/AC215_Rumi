"""Which papers a Hacker News story is about, tried in this order:

1. url: the story, or a link in its text, points to the paper (arXiv, alphaXiv or Hugging Face).
2. id_in_text: its title or text names the paper's arXiv id, e.g. "arXiv:2610.13252".
3. title: its title matches one of our papers' titles (rapidfuzz ratio >= 95).

The first two are certain (confidence 1). A title match has the similarity as its confidence
and needs a title of 5 words or more: short titles ("Scaling Laws") match unrelated papers.
"""

import html
import re

from rapidfuzz import fuzz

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


def paper_ids_in_urls(*texts: str) -> set[str]:
    """arXiv ids of the paper pages linked in these texts (the story's URL, its text)."""
    return {m.group(1) for text in texts for m in PAPER_URL.finditer(text or "")}


def paper_ids_in_text(text: str, known: set[str]) -> set[str]:
    """arXiv ids named in the text: written as "arXiv:<id>", or bare if it is a paper we have
    (a bare number like 2610.13252 could be anything else)."""
    named = {m.group(1) for m in NAMED_ID.finditer(text)}
    bare = {m.group(1) for m in BARE_ID.finditer(text)} & known
    return named | bare


def normalize_title(title: str) -> str:
    """Lowercase words only: no LaTeX ($...$), no brackets ([pdf], (2026)), no punctuation, and
    no "Show HN:" in front, so a story's title and its paper's title compare equal."""
    title = re.sub(r"^\s*(show|ask|tell) hn:\s*", "", title, flags=re.IGNORECASE)
    title = re.sub(r"\$[^$]*\$|\[[^\]]*\]|\([^)]*\)", " ", title)
    return " ".join(re.sub(r"[^\w\s]", " ", title.lower()).split())


def plain_text(story_html: str | None) -> str:
    """A story's own text (Ask HN, Show HN) as plain text; the API gives it as HTML."""
    return html.unescape(re.sub(r"<[^>]+>", " ", story_html or ""))


def link_story(story: dict, papers: dict[str, str]) -> list[tuple[str, str, float]]:
    """The papers this story is about, as (arXiv id, method, confidence), best method first.

    papers: our papers' arXiv ids and titles. A url or id_in_text link can name a paper we
    don't have (another day, another field); a title link can only find one of ours.
    """
    text = plain_text(story.get("story_text"))
    found: dict[str, tuple[str, float]] = {}
    for arxiv_id in paper_ids_in_urls(story.get("url") or "", story.get("story_text") or ""):
        found[arxiv_id] = ("url", 1.0)
    for arxiv_id in paper_ids_in_text(f"{story['title']} {text}", set(papers)):
        found.setdefault(arxiv_id, ("id_in_text", 1.0))
    title = normalize_title(story["title"])
    if len(title.split()) >= MIN_TITLE_WORDS:
        for arxiv_id, paper_title in papers.items():
            similarity = fuzz.ratio(title, normalize_title(paper_title))
            if similarity >= MIN_SIMILARITY and arxiv_id not in found:
                found[arxiv_id] = ("title", round(similarity / 100, 3))
    return [(arxiv_id, method, confidence) for arxiv_id, (method, confidence) in found.items()]
