"""Which of our papers a Bluesky post is about, and which posts are left out.

Every rule here was measured on 295 accounts posting arXiv links on 10/12 and on our papers' posts
of 10/09 to 10/30, labelled by hand, then checked on 84 other accounts from 11/17 to 11/19
(README, "Which posts are kept").
"""

import hashlib
import re
from datetime import datetime

from rumi_common.links import PAPER_URL, link_post

# Labels that make Bluesky itself hide a post or an account from a logged-out reader, as Rumi's
# readers are: the author's own "don't show me logged out", moderation, adult content.
HIDDEN = {"!no-unauthenticated", "!hide", "!takedown", "!suspend", "!warn",
          "porn", "sexual", "nudity", "graphic-media", "gore", "spam"}  # fmt: skip
SELF_LABELLED = {"bot", "!automation"}  # an account that labels itself automated

# An account's own statement that it is a bot or an automated feed, in its description. "bot"
# must close the phrase ("I'm a bot.", "a bot that posts", "this is a bot account"), so that
# "a bot researcher" or "I study social bots" don't count; "Not a bot" never does.
_BOT = r"bot(?=\s*(?:[.,;:!)]|$|account\b|that\b|which\b|posting\b|reporting\b|surveying\b))"
FEED_BIO = re.compile(
    rf"(?<!not )\b(?:i'?m |i am |this is )?an?\s+(?:[\w.-]+\s+){{0,3}}{_BOT}"
    r"|\bunofficial\s+(?:[\w-]+\s+)?(?:bot|mirror)\b"
    r"|\bautomated\s+(?:account|updates?|news|posts?|feed|stream)\b"
    r"|\b(?:posts?|generated|updated)\s+automatically\b|\bautonomous account\b"
    r"|\barxiv\.org/rss\b|\bnew submissions (?:in|on|to) arxiv\b",
    re.IGNORECASE | re.MULTILINE,
)
# "bot" as a word of the name or the handle: "Hacker News Bot", listing-bot.bsky.social.
FEED_NAME = re.compile(r"(?<!not a )(?<![\w])bots?(?![\w])", re.IGNORECASE)
# The posting rate that marks a feed: above every one of the 167 people labelled (most: 37.6 a
# day), and only for an account at least a month old, so one long thread is not a rate.
MAX_POSTS_A_DAY = 50
MIN_AGE_DAYS = 30

# Fewer of its own words than this, and a post is a bare link: "Wow arxiv.org/abs/2610.00001".
MIN_OWN_WORDS = 3
# What a post's words are counted without: links as written (with or without https://),
# hashtags and mentions.
LINK = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")
TAG = re.compile(r"[#@]\S+")
# Chinese and Japanese are written without spaces: a run of their characters counts one word
# per two characters, the usual length of a Chinese word.
CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿]+")
WORD = re.compile(r"[^\W\d_]{2,}")  # letters only: numbers and ids aren't words of one's own
GENERIC = {"arxiv", "paper", "new", "preprint", "pdf", "via", "link", "code", "blog"}
# An item id the app accepts as one path segment.
SAFE_ID = re.compile(r"[a-z]+:[A-Za-z0-9_-][A-Za-z0-9_.-]*")
MAX_ID = 100

METHODS = ["url", "id_in_text", "title"]  # the linker's methods, surest first


def cards(post: dict) -> list[dict]:
    """The link card under a post (a page's address, title and description), if any."""
    embed = post["record"].get("embed") or {}
    return [c for c in (embed.get("external"), (embed.get("media") or {}).get("external")) if c]


def links_in(post: dict) -> list[str]:
    """Where a post's links are: its text, its links' targets (the text may show them cut,
    "github.com/example/rep..."), and its link card."""
    record = post["record"]
    urls = [record.get("text", "")]
    for facet in record.get("facets") or []:
        urls += [feature.get("uri", "") for feature in facet.get("features", [])]
    return urls + [card.get("uri", "") for card in cards(post)]


def link_bluesky_post(post: dict, papers: dict[str, str]) -> list[tuple[str, str, float]]:
    """Our papers this post is about, as (item id, method, confidence), surest method first,
    then by id. A post has no title, so the linker gets none: it is matched by URL and by id,
    never as a title. The id may be in its link card only: a blog post about the paper."""
    card_text = " ".join(f"{c.get('title', '')} {c.get('description', '')}" for c in cards(post))
    text = f"{post['record'].get('text', '')} {card_text}"
    found = [link for link in link_post("", text, links_in(post), papers) if link[0] in papers]
    return sorted(found, key=lambda link: (METHODS.index(link[1]), link[0]))


def own_words(text: str, titles: list[str]) -> int:
    """How many words a post has besides its links, hashtags, mentions, the papers' titles and
    words that only say "here is a paper"."""
    known = GENERIC | {word for title in titles for word in WORD.findall(title.lower())}
    rest = TAG.sub(" ", LINK.sub(" ", text)).lower()
    cjk = sum(len(run) // 2 for run in CJK.findall(rest))
    return cjk + sum(word not in known for word in WORD.findall(CJK.sub(" ", rest)))


def labels(view: dict) -> set[str]:
    return {label["val"] for label in view.get("labels") or []}


def hidden(post: dict, profile: dict | None = None) -> bool:
    """Bluesky hides it from logged-out readers. No profile: the account is gone."""
    if profile is not None and not profile:
        return True
    return bool((labels(post) | labels(post["author"]) | labels(profile or {})) & HIDDEN)


def says_feed(profile: dict) -> bool:
    handle = profile.get("handle", "").removesuffix(".bsky.social")
    return bool(
        FEED_BIO.search(profile.get("description") or "")
        or FEED_NAME.search(profile.get("displayName") or "")
        or FEED_NAME.search(handle)
    )


def posts_a_day(profile: dict, read_at: str) -> float:
    """The account's posts over its age when read; 0 under MIN_AGE_DAYS or of unknown age."""
    if not profile.get("createdAt"):
        return 0
    age = (datetime.fromisoformat(read_at) - datetime.fromisoformat(profile["createdAt"])).days
    return (profile.get("postsCount") or 0) / age if age >= MIN_AGE_DAYS else 0


def automated(post: dict, profile: dict) -> bool:
    """The account labels itself a bot, says it is a bot or a feed, or posts like one."""
    return bool(
        (labels(post["author"]) | labels(profile)) & SELF_LABELLED
        or says_feed(profile)
        or posts_a_day(profile, post["fetched_at"]) > MAX_POSTS_A_DAY
    )


def left_out(post: dict, profile: dict, titles: list[str]) -> str | None:
    """Why this post is left out ("hidden", "automated", "bare_link"), or None to keep it."""
    if hidden(post, profile):
        return "hidden"
    if automated(post, profile):
        return "automated"
    if own_words(post["record"].get("text", ""), titles) < MIN_OWN_WORDS:
        return "bare_link"
    return None


def post_id(uri: str) -> str:
    """The item id of the post at this at:// address: its account and record key, which make it
    unique, when they fit the app's id rule; else a hash of the address."""
    did, rkey = uri.removeprefix("at://").split("/")[0], uri.rsplit("/", 1)[-1]
    readable = f"bluesky:{did.removeprefix('did:').replace(':', '-')}-{rkey}"
    if SAFE_ID.fullmatch(readable) and len(readable) <= MAX_ID:
        return readable
    return f"bluesky:h-{hashlib.sha256(uri.encode()).hexdigest()[:32]}"


def paper_link(post: dict, paper_id: str) -> str:
    """The post's own link to this paper's page (arXiv, alphaXiv, Hugging Face), else its arXiv
    page (a post may name the id with no link, or link to a page about it elsewhere)."""
    arxiv_id = paper_id.split(":", 1)[1]
    for url in links_in(post)[1:]:
        match = PAPER_URL.search(url)
        if match and match.group(1) == arxiv_id:
            return url
    return f"https://arxiv.org/abs/{arxiv_id}"
