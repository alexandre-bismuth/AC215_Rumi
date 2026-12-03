"""ingest_bluesky: the Bluesky posts of one day that comment on our papers -> Items and
ItemLinks; then the posts kept over the PAPER_DAYS before it, read again.

A Bluesky post is never an item of its own: like a Hacker News story, it is a comment on one of
our papers, shown in that paper's discussion and counted in how hot it is.

Reads:  Bluesky's public API (no account); normalized/items/arxiv/<day>.jsonl for the papers
        of that day and the PAPER_DAYS before it; normalized/items/bluesky/ of those days
Writes: raw/bluesky/<day>/ (the API's answers), normalized/items/bluesky/<day>.jsonl,
        derived/links/bluesky/<day>.jsonl, plus a run manifest; recheck rewrites the same two
        files of each of the PAPER_DAYS before that has posts

run_day:
1. every post of <day> (rumi_common.days.day_window) that names one of those papers' arXiv ids
2. link each one to papers (rules.py) and keep only links to our papers
3. leave out what adds nothing for a reader (rules.left_out): posts Bluesky hides from
   logged-out readers, automated accounts, posts with no words of their own
4. one Item per post kept, one ItemLink per paper it's about; manifest

recheck: each post kept over the PAPER_DAYS before <day>, read again. A post Bluesky no longer
shows (deleted, or now hidden) is removed; the others get today's likes and replies.
"""

import argparse
import logging
import os
import shutil
from datetime import UTC, date, datetime, timedelta

from bluesky_client import BlueskyClient, current_posts, posts_naming, profiles
from pydantic import ValidationError
from rules import MIN_OWN_WORDS, hidden, left_out, link_bluesky_post, paper_link, post_id
from rumi_common import paths
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.links import recent_papers
from rumi_common.manifest import Run
from rumi_common.schemas import Item, ItemLink, PostDetails

log = logging.getLogger("ingest_bluesky")

PAPER_DAYS = 21  # how far back a post can find its paper: 28 of 30 comments (README)
# recheck's safety bound (too_many_removed): chosen, not measured.
MAX_REMOVED = 5
MAX_REMOVED_SHARE = 0.2


def to_item(post: dict, link: str, run_id: str, ingested_at: datetime) -> Item:
    did, rkey = post["author"]["did"], post["uri"].rsplit("/", 1)[-1]
    return Item(
        item_id=post_id(post["uri"]),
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
            discussion_url=f"https://bsky.app/profile/{did}/post/{rkey}",
            fetched_at=post["fetched_at"],
        ),
        run_id=run_id,
    )


def at_uri(item: Item) -> str:
    """The post's at:// address, from its page (https://bsky.app/profile/<did>/post/<rkey>)."""
    did, rkey = item.details.discussion_url.split("/profile/", 1)[1].split("/post/")
    return f"at://{did}/app.bsky.feed.post/{rkey}"


def run_day(day: date, client: BlueskyClient | None = None, refresh: bool = False) -> None:
    run = Run("ingest_bluesky", params={"day": day.isoformat(), "paper_days": PAPER_DAYS,
                                        "min_own_words": MIN_OWN_WORDS})  # fmt: skip
    papers = recent_papers(day, PAPER_DAYS, run)
    arxiv_ids = sorted(p.split(":", 1)[1] for p in papers if p.startswith("arxiv:"))
    if not arxiv_ids:
        # Writing an empty day would make load_posts erase the posts loaded for it.
        raise FileNotFoundError(f"no papers of {day} or the {PAPER_DAYS} days before to match")
    raw = paths.raw_dir("bluesky", day)
    if refresh and raw.exists():
        shutil.rmtree(raw)  # ask again, and keep no answer about posts no longer shown

    # 1. The day's posts naming our papers. A refusal stops here, before anything is written.
    client = client or BlueskyClient()
    posts = posts_naming(client, arxiv_ids, day, raw, refresh)

    # 2. Link, keeping only our papers (a post may name an id in passing).
    linked = [(post, found) for post in posts if (found := link_bluesky_post(post, papers))]
    authors = sorted({post["author"]["did"] for post, _ in linked})
    accounts = profiles(client, authors, raw, refresh) if authors else {}
    client.close()

    # 3-4. Leave out what adds nothing, then write.
    ingested_at = datetime.now(UTC)
    items, links, methods, dropped = [], [], {}, {}
    for post, found in sorted(linked, key=lambda pair: pair[0]["uri"]):
        titles = [papers[paper_id] for paper_id, _, _ in found]
        reason = left_out(post, accounts.get(post["author"]["did"], {}), titles)
        if not reason:
            try:
                item = to_item(post, paper_link(post, found[0][0]), run.run_id, ingested_at)
            except (ValidationError, KeyError, ValueError) as error:  # one odd post, not the day
                log.warning("left out %s, which doesn't fit an Item: %s", post.get("uri"), error)
                reason = "invalid"
        if reason:
            dropped[reason] = dropped.get(reason, 0) + 1
            continue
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
        run.add_output(output)
    papers_kept = len({link.dst_item for link in links})
    log.info("%d papers, %d posts naming them, %d about them. Left out %s. Kept %d posts, "
             "%d links %s, %d papers", len(papers), len(posts), len(linked), dropped, len(items),
             len(links), methods, papers_kept)  # fmt: skip
    log.info("wrote %s", run.save())


def recheck(
    day: date, client: BlueskyClient | None = None, refresh: bool = False,
    allow_removals: bool = False,
) -> list[date]:  # fmt: skip
    """Read again the posts kept over the PAPER_DAYS before <day>: remove those Bluesky no
    longer shows, update the others' likes and replies. Returns the days rewritten, which
    load_posts must load again.

    Every answer is read before any file is written, and a post is removed only when a
    successful answer leaves it out: a failure raises, and changes nothing. So does an answer
    that would remove too many at once (too_many_removed), unless allow_removals.
    """
    run = Run("ingest_bluesky", params={"recheck": day.isoformat(), "paper_days": PAPER_DAYS})
    kept = {}  # day -> (items, links)
    for back in range(1, PAPER_DAYS + 1):
        items_file = paths.items_file("bluesky", day - timedelta(days=back))
        if items_file.exists():
            run.add_input(items_file)
            links_file = paths.links_file("bluesky", day - timedelta(days=back))
            links = read_jsonl(links_file, ItemLink) if links_file.exists() else []
            kept[day - timedelta(days=back)] = (read_jsonl(items_file, Item), links)
    uris = sorted({at_uri(item) for items, _ in kept.values() for item in items})
    if not uris:
        log.info("recheck: no post kept in the %d days before %s", PAPER_DAYS, day)
        return []

    client = client or BlueskyClient()
    now = current_posts(client, uris, paths.raw_dir("bluesky", day), refresh)
    client.close()

    # Every day's posts as they are now, before anything is written.
    updated, removed = {}, 0
    for old_day, (items, links) in sorted(kept.items()):
        fresh = []
        for item in items:
            post = now.get(at_uri(item))
            if post is None or hidden(post):
                removed += 1
                continue
            details = PostDetails.model_validate(item.details.model_dump() | {
                "points": post.get("likeCount") or 0, "comments": post.get("replyCount") or 0,
                "fetched_at": post["fetched_at"]})  # fmt: skip
            fresh.append(item.model_copy(update={"details": details}))
        if fresh != items:
            updated[old_day] = (fresh, links)
    run.params |= {"asked": len(uris), "removed": removed}  # so the real rate gets measured
    if too_many_removed(removed, len(uris)) and not allow_removals:
        log.info("wrote %s", run.save())
        raise RuntimeError(
            f"recheck would remove {removed} of {len(uris)} posts: more likely a bad answer "
            "than real deletions, so nothing was changed. Look at the saved answers, then run "
            "again with --refresh; if the deletions are real, with --allow-removals"
        )

    for old_day, (fresh, links) in updated.items():
        ids = {item.item_id for item in fresh}
        write_jsonl(paths.items_file("bluesky", old_day), fresh)
        write_jsonl(
            paths.links_file("bluesky", old_day), [lk for lk in links if lk.src_item in ids]
        )
        run.add_output(paths.items_file("bluesky", old_day))
        run.add_output(paths.links_file("bluesky", old_day))
    log.info("recheck: %d posts read again, %d removed; days rewritten %s", len(uris), removed,
             [d.isoformat() for d in updated])  # fmt: skip
    log.info("wrote %s", run.save())
    return list(updated)


def too_many_removed(removed: int, asked: int) -> bool:
    """A safety bound, not a measured rate: more than MAX_REMOVED posts and more than
    MAX_REMOVED_SHARE of those asked. Real deletions are rare (0 of 28 on 10/31), so many at
    once is more likely a degraded answer, which would otherwise remove comments for good."""
    return removed > MAX_REMOVED and removed > MAX_REMOVED_SHARE * asked


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one day of Bluesky posts about our papers.")
    p.add_argument("--refresh", action="store_true", help="ask the API again even if saved")
    p.add_argument("--allow-removals", action="store_true",
                   help="let recheck remove more posts than its safety bound")  # fmt: skip
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args, rumi_day = parse_args(), date.fromisoformat(os.environ["RUMI_DAY"])
    run_day(rumi_day, refresh=args.refresh)
    recheck(rumi_day, refresh=args.refresh, allow_removals=args.allow_removals)
