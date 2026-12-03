"""ingest_hn: the Hacker News stories of one day that discuss papers -> Items and ItemLinks.

Reads:  Hacker News's search API (Algolia); normalized/items/arxiv/<day>.jsonl for the papers
        of that day and the PAPER_DAYS before it
Writes: raw/hn/<day>/ (the API's answers), normalized/items/hn/<day>.jsonl,
        derived/links/hn/<day>.jsonl, plus a run manifest

Steps:
1. every story posted in the edition <day>: from the daily run's hour the day before to that
   hour on <day> (rumi_common/days.py), about 940 a day
2. link each one to papers (rumi_common/links.py): by URL, by an id in its text, then by title
3. keep a story if it is about one of our papers, or if it links to any paper and has
   MIN_POINTS points or more; one Item per story kept, one ItemLink per paper it's about
4. manifest

A paper is discussed in the days after it is submitted, so a story of <day> is matched against
the papers of the PAPER_DAYS before it too. Points are read once and saved: the daily run
reads the edition before again with --refresh, once they have grown.
"""

import argparse
import logging
import os
import re
from datetime import UTC, date, datetime

from hn_client import HNClient, stories
from rumi_common import paths
from rumi_common.days import edition_window
from rumi_common.jsonl import write_jsonl
from rumi_common.links import link_post, plain_text, recent_papers
from rumi_common.manifest import Run
from rumi_common.schemas import Item, ItemLink, PostDetails

log = logging.getLogger("ingest_hn")

# A research story with 10 points or more is in HN's top 10% (about 1 a day) and likely reached
# the front page. Stories about our own papers are kept whatever their points.
MIN_POINTS = 10
PAPER_DAYS = 7  # how far back a story can find its paper
# What HN puts in front of some titles: not part of the title a paper's is compared with.
HN_PREFIX = re.compile(r"^\s*(show|ask|tell) hn:\s*", re.IGNORECASE)


def link_story(story: dict, papers: dict[str, str]) -> list[tuple[str, str, float]]:
    """The papers this story is about, as (item id, method, confidence): link_post, given the
    story's title without "Show HN:", its text, and where its links are (its URL, its text's
    HTML)."""
    return link_post(
        HN_PREFIX.sub("", story["title"]),
        plain_text(story.get("story_text")),
        [story.get("url"), story.get("story_text")],
        papers,
    )


def to_item(story: dict, run_id: str, ingested_at: datetime) -> Item:
    discussion_url = f"https://news.ycombinator.com/item?id={story['objectID']}"
    return Item(
        item_id=f"hn:{story['objectID']}",
        kind="post",
        source="hn",
        title=story["title"],
        text=plain_text(story.get("story_text")).strip(),
        url=story.get("url") or discussion_url,  # Ask HN and Show HN posts may link nowhere
        published_at=datetime.fromtimestamp(story["created_at_i"], UTC),
        ingested_at=ingested_at,
        details=PostDetails(
            author=story["author"],
            points=story.get("points") or 0,
            comments=story.get("num_comments") or 0,
            discussion_url=discussion_url,
            fetched_at=story["fetched_at"],
        ),
        run_id=run_id,
    )


def run_day(day: date, client: HNClient | None = None, refresh: bool = False) -> None:
    run = Run("ingest_hn", params={"day": day.isoformat(), "min_points": MIN_POINTS,
                                   "paper_days": PAPER_DAYS})  # fmt: skip
    papers = recent_papers(day, PAPER_DAYS, run)
    raw = paths.raw_dir("hn", day)

    # 1. The edition's stories, from the run's hour the day before to the run's hour.
    start, end = (int(moment.timestamp()) for moment in edition_window(day))
    client = client or HNClient()
    day_stories = stories(client, start, end, raw, refresh)
    client.close()

    # 2-3. Link, then keep what is about a paper.
    ingested_at = datetime.now(UTC)
    items, links, methods = [], [], {}
    for story in day_stories:
        found = link_story(story, papers)
        about_ours = any(paper_id in papers for paper_id, _, _ in found)
        popular = (story.get("points") or 0) >= MIN_POINTS
        if not found or not (about_ours or popular):
            continue
        item = to_item(story, run.run_id, ingested_at)
        items.append(item)
        for paper_id, method, confidence in found:
            links.append(ItemLink(src_item=item.item_id, dst_item=paper_id,
                                  relation="discusses", method=method, confidence=confidence,
                                  run_id=run.run_id))  # fmt: skip
            methods[method] = methods.get(method, 0) + 1

    items_file, links_file = paths.items_file("hn", day), paths.links_file("hn", day)
    write_jsonl(items_file, items)
    write_jsonl(links_file, links)

    # 4. Manifest: the raw folder pins down the API's answers.
    for output in (raw, items_file, links_file):
        run.add_output(output)
    ours = {link.dst_item for link in links if link.dst_item in papers}
    log.info("%d stories, %d papers to match. Kept %d stories, %d links %s, %d of our papers",
             len(day_stories), len(papers), len(items), len(links), methods, len(ours))  # fmt: skip
    log.info("wrote %s", run.save())


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one day of HN stories about papers (RUMI_DAY).")
    p.add_argument("--refresh", action="store_true", help="ask the API again even if saved")
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    run_day(date.fromisoformat(os.environ["RUMI_DAY"]), refresh=parse_args().refresh)
