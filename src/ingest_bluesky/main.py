"""ingest_bluesky: the Bluesky posts of one day that comment on our papers -> Items and ItemLinks.

A Bluesky post is never an item of its own: like a Hacker News story, it is a comment on one of
our papers, shown in that paper's discussion and counted in how hot it is.

Reads:  Bluesky's public API (no account); normalized/items/arxiv/<day>.jsonl for the papers
        of that day and the PAPER_DAYS before it
Writes: raw/bluesky/<day>/ (the API's answers), normalized/items/bluesky/<day>.jsonl,
        derived/links/bluesky/<day>.jsonl, plus a run manifest

Steps:
1. every post of <day> (UTC) that names one of those papers' arXiv ids
2. link each one to papers (rumi_common/links.py) and keep only links to our papers
3. leave out what adds nothing for a reader (`left_out`): accounts that hide from logged-out
   readers, automated accounts, posts with no words of their own
4. one Item per post kept, one ItemLink per paper it's about; manifest
"""

import argparse
import logging
import os
import re
from datetime import UTC, date, datetime

from bluesky_client import BlueskyClient, posts_naming, profiles
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.links import PAPER_URL, link_post, recent_papers
from rumi_common.manifest import Run
from rumi_common.schemas import Item, ItemLink, PostDetails

log = logging.getLogger("ingest_bluesky")

PAPER_DAYS = 21  # how far back a post can find its paper: 17 of 18 comments (README)
# An account posting more than this a day, on average since it was made, is a feed: the most
# active person in the sample of 10/09 posted 9 a day, the feeds only this rule caught 21 to 80.
MAX_POSTS_A_DAY = 15
# Fewer of its own words than this, and a post is a bare link: "NCM arxiv.org/abs/2610.14162".
MIN_OWN_WORDS = 3

# An account that says it is automated, in its handle, name or description.
AUTOMATED = re.compile(r"\bbots?\b|🤖|\bautomated\b|\bautomatically\b|\brss\b", re.IGNORECASE)
# What a post's words are counted without: links as written (with or without https://),
# hashtags and mentions.
LINK = re.compile(r"https?://\S+|\b[\w-]+(?:\.[\w-]+)+/\S*")
TAG = re.compile(r"[#@]\S+")
WORD = re.compile(r"[^\W\d_]{2,}")  # letters only: numbers and ids aren't words of one's own
# Words that say only "here is a paper".
GENERIC = {"arxiv", "paper", "new", "preprint", "pdf", "via", "link", "code", "blog"}


def cards(post: dict) -> list[dict]:
    """The link card under a post (a page's address, title and description), if any."""
    embed = post["record"].get("embed") or {}
    return [c for c in (embed.get("external"), (embed.get("media") or {}).get("external")) if c]


def links_in(post: dict) -> list[str]:
    """Where a post's links are: its text, its links' targets (the text may show them cut,
    "github.com/Gen-Verse/RS..."), and its link card."""
    record = post["record"]
    urls = [record.get("text", "")]
    for facet in record.get("facets") or []:
        urls += [feature.get("uri", "") for feature in facet.get("features", [])]
    return urls + [card.get("uri", "") for card in cards(post)]


def link_bluesky_post(post: dict, papers: dict[str, str]) -> list[tuple[str, str, float]]:
    """Our papers this post is about, as (item id, method, confidence). A post has no title, so
    the linker gets none: it is matched by URL and by id, never as a title. The id may be in
    its link card only: a blog post about the paper, "arXiv:2610.14224" in its description."""
    card_text = " ".join(f"{c.get('title', '')} {c.get('description', '')}" for c in cards(post))
    text = f"{post['record'].get('text', '')} {card_text}"
    found = link_post("", text, links_in(post), papers)
    return [link for link in found if link[0] in papers]


def own_words(text: str, titles: list[str]) -> int:
    """How many words a post has besides its links, hashtags, mentions, the papers' titles and
    words that only say "here is a paper"."""
    known = GENERIC | {word for title in titles for word in WORD.findall(title.lower())}
    rest = TAG.sub(" ", LINK.sub(" ", text)).lower()
    return sum(word not in known for word in WORD.findall(rest))


def labels(view: dict) -> set[str]:
    return {label["val"] for label in view.get("labels") or []}


def posts_a_day(profile: dict, post: dict) -> float:
    """The account's posts so far over its age in days when it was read; 0 if its age is
    unknown (a profile without createdAt: an account with no age isn't called a feed)."""
    if not profile.get("createdAt"):
        return 0
    age = datetime.fromisoformat(post["fetched_at"]) - datetime.fromisoformat(profile["createdAt"])
    return (profile.get("postsCount") or 0) / max(1, age.days)


def left_out(post: dict, profile: dict, titles: list[str]) -> str | None:
    """Why this post is left out, or None to keep it. In this order:

    hidden: its author asked logged-out readers not to see them (`!no-unauthenticated`), or the
        post or its author carries a moderation label. Rumi's readers are logged out of Bluesky.
    automated: the account labels itself a bot, says it is automated, or posts more than
        MAX_POSTS_A_DAY a day: feeds that post every new paper, or a summary written by a
        model.
    bare_link: fewer than MIN_OWN_WORDS words of its own: the paper's title and a link.
    """
    author_labels = labels(post["author"]) | labels(profile)
    if not profile or labels(post) or author_labels - {"bot", "!automation"}:
        return "hidden"  # no profile: the account was deleted or taken down
    said = " ".join(profile.get(k) or "" for k in ("handle", "displayName", "description"))
    if author_labels or AUTOMATED.search(said) or posts_a_day(profile, post) > MAX_POSTS_A_DAY:
        return "automated"
    if own_words(post["record"].get("text", ""), titles) < MIN_OWN_WORDS:
        return "bare_link"
    return None


def to_item(post: dict, link: str, run_id: str, ingested_at: datetime) -> Item:
    did, rkey = post["author"]["did"], post["uri"].rsplit("/", 1)[-1]
    discussion_url = f"https://bsky.app/profile/{did}/post/{rkey}"
    return Item(
        # A record key is unique only within its account, so the id names both.
        item_id=f"bluesky:{did.removeprefix('did:').replace(':', '-')}-{rkey}",
        kind="post",
        source="bluesky",
        title="",  # a Bluesky post has no title
        text=post["record"].get("text", ""),  # the comment, as the person wrote it
        url=link,  # what it links to: the paper
        published_at=post["record"]["createdAt"],
        ingested_at=ingested_at,
        details=PostDetails(
            author=post["author"]["handle"],
            points=post.get("likeCount") or 0,
            comments=post.get("replyCount") or 0,
            discussion_url=discussion_url,
            fetched_at=post["fetched_at"],
        ),
        run_id=run_id,
    )


def paper_link(post: dict, paper_id: str) -> str:
    """The post's own link to this paper's page (arXiv, alphaXiv, Hugging Face), else its arXiv
    page (a post may name the id with no link, or link to a page about it elsewhere)."""
    arxiv_id = paper_id.split(":", 1)[1]
    for url in links_in(post)[1:]:
        match = PAPER_URL.search(url)
        if match and match.group(1) == arxiv_id:
            return url
    return f"https://arxiv.org/abs/{arxiv_id}"


def run_day(day: date, client: BlueskyClient | None = None, refresh: bool = False) -> None:
    run = Run("ingest_bluesky", params={"day": day.isoformat(), "paper_days": PAPER_DAYS,
                                        "max_posts_a_day": MAX_POSTS_A_DAY,
                                        "min_own_words": MIN_OWN_WORDS})  # fmt: skip
    papers = recent_papers(day, PAPER_DAYS, run)
    raw = paths.raw_dir("bluesky", day)

    # 1. The day's posts naming our papers. A refusal stops here, before anything is written:
    # an empty file would make load_posts erase the day's posts.
    client = client or BlueskyClient()
    arxiv_ids = sorted(p.split(":", 1)[1] for p in papers if p.startswith("arxiv:"))
    posts = posts_naming(client, arxiv_ids, day, raw, refresh) if arxiv_ids else []

    # 2. Link, keeping only our papers (a post may name an id in passing).
    linked = [(post, found) for post in posts if (found := link_bluesky_post(post, papers))]
    authors = sorted({post["author"]["did"] for post, _ in linked})
    accounts = profiles(client, authors, raw, refresh) if authors else {}
    client.close()

    # 3-4. Leave out what adds nothing, then write.
    ingested_at = datetime.now(UTC)
    items, links, methods, dropped = [], [], {}, {}
    for post, found in linked:
        titles = [papers[paper_id] for paper_id, _, _ in found]
        reason = left_out(post, accounts.get(post["author"]["did"], {}), titles)
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
        item = to_item(post, paper_link(post, found[0][0]), run.run_id, ingested_at)
        items.append(item)
        for paper_id, method, confidence in found:
            links.append(ItemLink(src_item=item.item_id, dst_item=paper_id,
                                  relation="discusses", method=method, confidence=confidence,
                                  run_id=run.run_id))  # fmt: skip
            methods[method] = methods.get(method, 0) + 1
    assert len({item.item_id for item in items}) == len(items), "two posts with one id"

    items_file, links_file = paths.items_file("bluesky", day), paths.links_file("bluesky", day)
    write_jsonl(items_file, items)
    write_jsonl(links_file, links)
    for output in (raw, items_file, links_file):
        if output.exists():  # no paper to look for: nothing was asked, nothing saved
            run.add_output(output)
    papers_kept = len({link.dst_item for link in links})
    log.info("%d papers, %d posts naming them, %d about them. Left out %s. Kept %d posts, "
             "%d links %s, %d papers", len(papers), len(posts), len(linked), dropped, len(items),
             len(links), methods, papers_kept)  # fmt: skip
    log.info("wrote %s", run.save())


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one day of Bluesky posts about our papers.")
    p.add_argument("--refresh", action="store_true", help="ask the API again even if saved")
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]), refresh=parse_args().refresh)
