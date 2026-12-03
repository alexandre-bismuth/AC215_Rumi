"""A post's text, from its page or from its feed: paragraphs under their headings, and its lead.

The same code for every lab, so a new lab needs no extractor of its own:
1. The post is the smallest element of the page that holds most of its paragraphs' text
   (POST_SHARE): the article, without the menus, the related posts or the footer around it.
2. Its headings and paragraphs are read in order. A heading that starts what follows a post
   ("Acknowledgements", "Keep reading", "Meet the authors") ends it.
"""

import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag

# Never part of a post's text.
NOT_TEXT = ["script", "style", "noscript", "svg", "nav", "footer", "header", "form", "aside",
            "button", "iframe", "figure", "template"]  # fmt: skip
HEADINGS = ["h1", "h2", "h3", "h4"]
BLOCKS = ["p", "li", "blockquote", "pre"]
# A paragraph this long is the post's own text: shorter lines are captions, buttons, bylines.
LONG_PARAGRAPH = 80
# The post is the smallest element with this share of the long paragraphs' text. On the ten
# labs' pages of 12/03 the article held 88% to 100% of it; the whole page holds the rest.
POST_SHARE = 0.85
# Headings after which a post has ended, as the ten labs write them (lowercase, without
# punctuation). Everything from such a heading on is left out.
END_HEADINGS = re.compile(
    r"^(acknowledge?ments?|footnotes?|references|related (posts|publications|articles|research)"
    r"|keep reading|read more|quick links|other posts of interest|more from|meet the authors?"
    r"|authors?|about the authors?|collections mentioned in this article.*|community"
    r"|get the latest news.*|join the new era of work|get openai for business updates"
    r"|share this( post| article)?|citation|cite this|explore more|you may also like"
    r"|recent posts|tags|topics)$"
)
LEAD_CHARS = 600  # a lead is a few sentences: at most this many characters
LEAD_MIN = 80  # a feed summary shorter than this is a label ("Generative AI"), not a lead
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'“(A-Z0-9])")


@dataclass
class Section:
    path: list[str]  # the headings it is under, outermost first; [] before the first one
    paragraphs: list[str]


def clean(text: str) -> str:
    return " ".join(text.split())


def post_element(soup: BeautifulSoup) -> Tag:
    """The smallest element holding POST_SHARE of the text of the page's long paragraphs."""
    paragraphs = [p for p in soup.find_all("p") if len(clean(p.get_text())) >= LONG_PARAGRAPH]
    total = sum(len(clean(p.get_text())) for p in paragraphs)
    if not total:
        return soup.body or soup
    covered: dict[int, int] = {}
    tags: dict[int, Tag] = {}
    for p in paragraphs:
        for parent in p.parents:
            covered[id(parent)] = covered.get(id(parent), 0) + len(clean(p.get_text()))
            tags[id(parent)] = parent
    candidates = [tags[key] for key, chars in covered.items() if chars >= POST_SHARE * total]
    return min(candidates, key=lambda tag: len(tag.get_text()))


def sections(html: str | bytes, title: str, whole: bool = False) -> list[Section]:
    """The post's paragraphs under their headings. `whole`: the HTML is the post itself (a
    feed's content:encoded), not a page around it."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(NOT_TEXT):
        tag.decompose()
    post = (soup.body or soup) if whole else post_element(soup)
    blocks = [
        tag
        for tag in post.find_all(HEADINGS + BLOCKS)
        if not (tag.name in BLOCKS and tag.find_parent(BLOCKS))
    ]  # a list item's own <p>: once
    long_chars = [len(t) if len(t := clean(tag.get_text(" "))) >= LONG_PARAGRAPH else 0
                  for tag in blocks]  # fmt: skip
    out = [Section([], [])]
    levels: list[tuple[int, str]] = []  # the open headings: (level, text)
    seen, skipping = set(), False
    for i, tag in enumerate(blocks):
        text = clean(tag.get_text(" "))
        if not text:
            continue
        if tag.name in HEADINGS:
            if tag.name == "h1" and text == clean(title):
                continue  # the title again
            if END_HEADINGS.match(re.sub(r"[^\w\s]", "", text).strip().lower()):
                # After most of the post, such a heading ends it. Before ("Quick links" under a
                # title), it is a box of links: only its own section is left out.
                if sum(long_chars[:i]) >= sum(long_chars) / 2:
                    break
                skipping = True
                continue
            skipping = False
            level = int(tag.name[1])
            levels = [(lv, h) for lv, h in levels if lv < level] + [(level, text)]
            out.append(Section([h for _, h in levels], []))
        elif not skipping and text not in seen:  # a pull quote or a repeated caption: once
            seen.add(text)
            out[-1].paragraphs.append(text)
    return [s for s in out if s.paragraphs]


def body_chars(parts: list[Section]) -> int:
    return sum(len(p) for s in parts for p in s.paragraphs)


def first_sentences(text: str, limit: int = LEAD_CHARS) -> str:
    """Whole sentences from the start of `text`, at most `limit` characters (at least one)."""
    lead = ""
    for sentence in SENTENCE_END.split(text):
        cut_off = not re.search(r"[.!?][\"'”)]?$", sentence)  # "It is open to [more"
        if lead and (cut_off or len(lead) + 1 + len(sentence) > limit):
            break
        lead = f"{lead} {sentence}".strip()
    return lead


def lead(description: str, parts: list[Section]) -> str:
    """A few of the post's own sentences: the feed's summary when it has one, else the first
    long paragraphs of the post that end a sentence (not a byline, a caption or a link)."""
    summary = first_sentences(description) if len(description) >= LEAD_MIN else ""
    if re.search(r"[.!?][\"'”)]?$", summary):
        return summary
    text = " ".join(
        p
        for s in parts
        for p in s.paragraphs
        if len(p) >= LONG_PARAGRAPH and re.search(r"[.!?][\"'”)]?$", p)
    )
    return first_sentences(text)
