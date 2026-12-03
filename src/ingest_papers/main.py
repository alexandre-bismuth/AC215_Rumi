"""ingest_papers: arXiv papers of one edition -> raw files + normalized Items.

Reads:  arXiv's nightly feed, the arXiv API and export.arxiv.org (the only step that uses the
        network); normalized/items/arxiv/ of the editions before, to skip papers already taken
Writes: raw/arxiv/<day>/ (the feed, API answers, HTML or PDF),
        normalized/items/arxiv/<day>.jsonl, plus a run manifest

Steps:
1. listing: the papers arXiv announced in this edition, new and newly cross-listed, from its
   nightly feed (saved raw); then each one from the API by id (saved raw)
2. full text: HTML, or the PDF if there is no HTML (HTML converts ~15x faster)
3. normalize: one Item per paper
4. manifest: what this run wrote

<day> is an edition (RUMI_DAY): what arrived from 9:30 am Eastern the day before to 9:30 am
Eastern on <day> (rumi_common/days.py). The feed holds only arXiv's latest batch, so an
edition is listed on its day, and a re-run reuses the saved feed. Saturday's and Sunday's
editions are empty (arXiv announces nothing on Friday and Saturday evenings); a weekday with no
batch in its window fails, since the feed isn't rebuilt yet. ARXIV_LISTING=
submission-day lists a UTC submission day from the API instead, as the example day and the
benchmark days were made. Re-running reuses the same folder and skips what is already
downloaded. RUMI_MAX_PAPERS keeps only the N newest papers (empty: the whole edition).
"""

import argparse
import logging
import os
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
from arxiv_client import ArxivClient
from download import download_by_id, download_fulltext, download_listing, fetch_feed
from normalize import license_of, parse_feed, to_item
from rumi_common import paths
from rumi_common.days import edition_window
from rumi_common.files import atomic
from rumi_common.jsonl import write_jsonl
from rumi_common.links import recent_papers
from rumi_common.manifest import Run

log = logging.getLogger("ingest_papers")

# NLP and machine learning, plus retrieval and statistical ML, which add few papers since most
# are cross-listed in cs.LG. About 330 papers a day, at most 442 (2026-11-12 to 11-18).
CATEGORIES = ["cs.CL", "cs.LG", "cs.AI", "cs.IR", "stat.ML"]
LISTINGS = ["edition", "submission-day"]  # ARXIV_LISTING
# A paper in one of the editions of the last 21 days isn't taken again, e.g. when it is later
# cross-listed into a second of our categories. 21 days: as long as its passages are kept.
EARLIER_EDITIONS = 21


def list_edition(
    client: ArxivClient, day: date, categories: list[str], raw: Path, refresh: bool, run: Run
) -> list[dict]:
    """The papers arXiv announced in the edition, new or newly cross-listed into our categories,
    as the API describes them. Empty on Saturday and Sunday, when arXiv has no batch."""
    start, end = edition_window(day)

    def in_window(announced: datetime | None) -> bool:
        return announced is not None and start <= announced < end

    feed = raw / "feed.xml"
    xml_bytes = feed.read_bytes() if feed.exists() and not refresh else None
    # A saved feed counts only if it holds this edition's batch: one saved before arXiv rebuilt
    # the feed is asked again.
    if xml_bytes is None or not in_window(parse_feed(xml_bytes)[0]):
        xml_bytes = fetch_feed(client, categories)
    announced, ids = parse_feed(xml_bytes)  # an unreadable feed raises here, before it is kept
    run.params["announced"] = announced.isoformat() if announced else None
    if announced and announced >= end:
        # Writing an empty edition here would let index empty a day that had papers.
        raise SystemExit(
            f"arXiv's feed holds the batch of {announced}, after the edition of {day}: a past "
            "edition can only be listed from its saved feed (ARXIV_LISTING=submission-day lists "
            "a submission day instead)"
        )
    with atomic(feed) as tmp:
        tmp.write_bytes(xml_bytes)  # raw layer: exactly what arXiv sent
    if not in_window(announced):
        # arXiv announces nothing on Friday and Saturday evenings: Saturday's and Sunday's
        # editions are empty. On another day the feed isn't rebuilt yet (or it's an arXiv
        # holiday): fail, so the run shows it, rather than an empty edition nobody retries.
        if day.weekday() < 5:
            raise SystemExit(
                f"arXiv's feed has no batch for the edition of {day} yet (it holds the batch of "
                f"{announced}): run the paper steps again once arXiv rebuilds it (~00:20 ET)"
            )
        log.info("no batch on a %s: the feed holds the batch of %s", f"{day:%A}", announced)
        return []
    earlier = recent_papers(day - timedelta(days=1), EARLIER_EDITIONS - 1, run)
    fresh = [i for i in ids if f"arxiv:{i.rsplit('v', 1)[0]}" not in earlier]
    log.info("feed of %s: %d papers, %d already in an earlier edition",
             announced, len(ids), len(ids) - len(fresh))  # fmt: skip
    run.params["feed_papers"], run.params["already_taken"] = len(ids), len(ids) - len(fresh)
    return download_by_id(client, fresh, raw / "listing", refresh)


def list_submission_day(
    client: ArxivClient, day: date, categories: list[str], raw: Path, refresh: bool
) -> list[dict]:
    """The papers submitted on `day` (UTC) in our categories, from the API, one category at a
    time. A paper can appear in several categories (cross-lists): kept once."""
    papers: dict[str, dict] = {}
    for category in categories:
        for paper in download_listing(client, category, day, raw / "listing", refresh):
            papers.setdefault(paper["id"], paper)
    return list(papers.values())


def run_day(
    day: date,
    categories: list[str],
    max_papers: int | None = None,
    refresh_listing: bool = False,
    listing: str = "edition",
) -> None:
    run = Run(
        "ingest_papers",
        params={"day": day.isoformat(), "listing": listing, "categories": categories,
                "max_papers": max_papers},
    )  # fmt: skip
    raw = paths.raw_dir("arxiv", day)
    client = ArxivClient()

    # 1. Listing.
    if listing == "edition":
        papers = list_edition(client, day, categories, raw, refresh_listing, run)
    else:
        papers = list_submission_day(client, day, categories, raw, refresh_listing)
    # Newest first across all categories: each listing is newest first, but the listings come
    # one after another, so cutting them as they are would fill RUMI_MAX_PAPERS with the first
    # category. Ties (same second) are broken by id, so the order never depends on the API.
    newest_first = sorted(papers, key=lambda p: (p["published"], p["id"]), reverse=True)
    selected = newest_first[:max_papers]
    log.info("%d unique papers, processing %d", len(papers), len(selected))

    # 2-3. Full text and Item. One failing paper must not stop the batch.
    ingested_at = datetime.now(UTC)
    items, formats, failed = [], Counter(), []
    for i, paper in enumerate(selected, 1):
        try:
            fulltext_format = download_fulltext(client, paper, raw)
            license_ = None
            if fulltext_format == "html":
                html = (raw / "html" / f"{paper['id']}.html").read_bytes()
                license_ = license_of(html)
        # Expected failures only: network (httpx), giving up after retries (RuntimeError),
        # disk (OSError), unparsable HTML (ValueError). A bug in our code still stops the run.
        except (httpx.HTTPError, RuntimeError, OSError, ValueError) as err:
            log.error("%s: failed (%s)", paper["id"], err)
            failed.append(paper["id"])
            fulltext_format, license_ = None, None
        formats[fulltext_format or "none"] += 1
        items.append(to_item(paper, fulltext_format, license_, run.run_id, ingested_at))
        log.info("[%d/%d] %s %s", i, len(selected), paper["id"], fulltext_format)
    client.close()

    out = paths.items_file("arxiv", day)
    write_jsonl(out, items)

    # 4. Manifest. The data comes from arXiv, so there is no input file: the raw folder (one
    #    checksum over the feed, listing pages, HTML and PDFs) pins it down.
    run.add_output(raw)
    run.add_output(out)
    log.info("Items: %d. Full text: %s. Failed: %s", len(items), dict(formats), failed or "none")
    log.info("wrote %s", run.save())


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one edition of arXiv papers (RUMI_DAY).")
    p.add_argument(
        "--categories", nargs="+", default=CATEGORIES, help=f"default: {' '.join(CATEGORIES)}"
    )
    p.add_argument(
        "--refresh-listing",
        action="store_true",
        help="ask for the feed and the API pages again even if saved",
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too much
    args = parse_args()
    max_papers = os.environ.get("RUMI_MAX_PAPERS")  # from .env; empty means the whole day
    listing = os.environ.get("ARXIV_LISTING") or "edition"  # from .env
    if listing not in LISTINGS:
        raise SystemExit(f"ARXIV_LISTING must be one of {LISTINGS}, not {listing!r}")
    run_day(
        date.fromisoformat(os.environ["RUMI_DAY"]),  # the edition (or day) to fetch, from .env
        args.categories,
        int(max_papers) if max_papers else None,
        args.refresh_listing,
        listing,
    )
