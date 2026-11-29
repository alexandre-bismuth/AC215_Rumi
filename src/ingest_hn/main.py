"""ingest_hn: the Hacker News stories of one day that discuss papers -> Items and ItemLinks.

Reads:  Hacker News's search API (Algolia); normalized/items/arxiv/<day>.jsonl for the papers
        of that day and the PAPER_DAYS before it
Writes: raw/hn/<day>/ (the API's answers), normalized/items/hn/<day>.jsonl,
        derived/links/hn/<day>.jsonl, plus a run manifest

Steps:
1. every story posted on <day> (UTC), about 940 a day
2. link each one to papers (links.py): by URL, by an id in its text, then by title
3. keep a story if it is about one of our papers, or if it links to any paper and has
   MIN_POINTS points or more; one Item per story kept, one ItemLink per paper it's about
4. manifest

A paper is discussed in the days after it is submitted, so a story of <day> is matched against
the papers of the PAPER_DAYS before it too. Run a day once its points have settled, a day or
two later: they are read once and saved.
"""

import argparse
import logging
import os
from datetime import UTC, date, datetime, time, timedelta

from hn_client import HNClient, stories
from links import link_story, plain_text
from rumi_common import paths
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Item, ItemLink, PostDetails

log = logging.getLogger("ingest_hn")

# A research story with 10 points or more is in HN's top 10% (about 1 a day) and likely reached
# the front page. Stories about our own papers are kept whatever their points.
MIN_POINTS = 10
PAPER_DAYS = 7  # how far back a story can find its paper


def our_papers(day: date, run: Run) -> dict[str, str]:
    """The arXiv ids and titles of the papers ingested for <day> and the PAPER_DAYS before it."""
    papers = {}
    for back in range(PAPER_DAYS + 1):
        items_file = paths.items_file("arxiv", day - timedelta(days=back))
        if items_file.exists():
            run.add_input(items_file)
            for item in read_jsonl(items_file, Item):
                papers[item.item_id.removeprefix("arxiv:")] = item.title
    return papers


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
    papers = our_papers(day, run)
    raw = paths.raw_dir("hn", day)

    # 1. The day's stories, midnight to midnight UTC.
    start = int(datetime.combine(day, time(), UTC).timestamp())
    client = client or HNClient()
    day_stories = stories(client, start, start + 86400, raw, refresh)
    client.close()

    # 2-3. Link, then keep what is about a paper.
    ingested_at = datetime.now(UTC)
    items, links, methods = [], [], {}
    for story in day_stories:
        found = link_story(story, papers)
        about_ours = any(arxiv_id in papers for arxiv_id, _, _ in found)
        popular = (story.get("points") or 0) >= MIN_POINTS
        if not found or not (about_ours or popular):
            continue
        item = to_item(story, run.run_id, ingested_at)
        items.append(item)
        for arxiv_id, method, confidence in found:
            links.append(ItemLink(src_item=item.item_id, dst_item=f"arxiv:{arxiv_id}",
                                  relation="discusses", method=method, confidence=confidence,
                                  run_id=run.run_id))  # fmt: skip
            methods[method] = methods.get(method, 0) + 1

    items_file, links_file = paths.items_file("hn", day), paths.links_file("hn", day)
    write_jsonl(items_file, items)
    write_jsonl(links_file, links)

    # 4. Manifest: the raw folder pins down the API's answers.
    for output in (raw, items_file, links_file):
        run.add_output(output)
    ours = {link.dst_item for link in links if link.dst_item.removeprefix("arxiv:") in papers}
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
