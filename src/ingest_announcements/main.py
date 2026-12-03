"""ingest_announcements: what the AI labs announced in one day -> Items, with their chunks.

Reads:  each lab's RSS feed (or sitemap) and the pages of its new posts (labs.py);
        normalized/items/<lab>/<day before>.jsonl, to skip what that day already showed
Writes: raw/<lab>/<day>/ (the feeds and pages, unchanged), normalized/items/<lab>/<day>.jsonl,
        derived/chunks/<lab>/<day>.jsonl, derived/figures/<lab>/<day>.jsonl (empty for now),
        plus a run manifest

For each lab, one at a time:
1. its feed (or sitemap): the posts published in the day's window (rumi_common/days.py) or in
   the window before, unless the day before already has them (LOOKBACK)
2. leave out what is not an announcement (rules.py), before fetching anything more
3. Gemini reads the title and the feed's summary of each post kept, and answers its type
   (classify.py); only a release, a research result or a policy statement goes on
4. its text, from the feed or its page; a post under MIN_CHARS characters is left out
5. one Item (kind "announcement": its lead as text, no details) and its chunks

A lab that had nothing writes three empty files. A lab whose site failed writes nothing for the
day (its files of an earlier run stay), the others are written, and the step exits 1 at the end.
A post Gemini could not type is left out and counted, and the step exits 1 too: a customer story
shown as news is worse than an announcement that arrives with a later run.
"""

import argparse
import hashlib
import logging
import os
import re
import sys
import time
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from urllib.parse import urlparse

import classify
import extract
import feeds
from chunking import Tokenizer, chunk_post
from classify import ANNOUNCEMENT_TYPES, Classifier, Unavailable
from labs import LABS, Lab
from rules import left_out
from rumi_common import paths
from rumi_common.days import day_window
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Chunk, Item
from web import Disallowed, Gone, Unreachable, Web, raw_name

log = logging.getLogger("ingest_announcements")

# Fewer characters of text than this, and the page didn't load or holds no post (Alexandre's
# rule): never summarized from a title.
MIN_CHARS = 500
# A post is looked for in the day's window and the one before: feeds date some posts before they
# appear (Apple and Anthropic give a day, read as midnight UTC; OpenAI rounds to the hour), and a
# day whose lab failed is caught up the next day. What the day before already wrote is skipped.
LOOKBACK = timedelta(days=1)
MAX_ID = 100  # characters in an item id, as the app accepts
UNSAFE = re.compile(r"[^A-Za-z0-9._-]")


class LabFailed(RuntimeError):
    """The lab's site failed (its feed or sitemap, or a page after 3 tries): nothing is written
    for it that day."""


def item_id(lab: Lab, url: str) -> str:
    """The item's id, "<source>:<slug>": the post's path without the lab's id_root, "/" written
    ".", unsafe characters "-"."""
    path = urlparse(url).path.removeprefix(lab.id_root)
    slug = UNSAFE.sub("-", ".".join(s for s in path.split("/") if s) or "index").lstrip(".")
    if len(lab.source) + 1 + len(slug) > MAX_ID:  # too long: cut, made unique by the address
        digest = hashlib.sha256(url.encode()).hexdigest()[:8]
        slug = f"{slug[: MAX_ID - len(lab.source) - 10]}-{digest}"
    return f"{lab.source}:{slug}"


def shown_before(lab: Lab, day: date) -> set[str]:
    previous = paths.items_file(lab.source, day - LOOKBACK)
    return {item.item_id for item in read_jsonl(previous, Item)} if previous.exists() else set()


def entries(lab: Lab, web: Web, day: date, start: datetime, end: datetime, counts: Counter,
            refresh: bool) -> list[feeds.Entry]:  # fmt: skip
    """The lab's posts published in [start, end)."""
    raw = paths.raw_dir(lab.source, day)
    if not lab.sitemap_paths:
        feed = web.get(lab.url, raw / "feed.xml", refresh)
        return [e for e in feeds.rss_entries(feed) if start <= e.published_at < end]
    # No feed: the pages its sitemap says changed since `start`, dated by the page itself.
    found = []
    for url, changed in feeds.sitemap_urls(web.get(lab.url, raw / "sitemap.xml", refresh)):
        path = urlparse(url).path
        posts = path.startswith(lab.sitemap_paths) and not path.startswith(lab.drop_paths)
        if not posts or not changed or changed < start:
            continue
        page = fetch(web, url, raw, counts, refresh)
        entry = feeds.page_entry(url, page) if page else None
        if entry is None:
            counts["not a post"] += page is not None
        elif start <= entry.published_at < end:
            found.append(entry)
    return found


def fetch(web: Web, url: str, raw, counts: Counter, refresh: bool) -> bytes | None:
    """A post's page, or None when it is gone or its site disallows it (counted)."""
    try:
        return web.get(url, raw / "pages" / raw_name(url, ".html"), refresh)
    except Gone:
        counts["gone"] += 1
    except Disallowed:
        counts["robots"] += 1
    return None


def type_of(lab: Lab, entry: feeds.Entry, classifier: Classifier, counts: Counter) -> str | None:
    """The post's type if it is an announcement (release, research, policy), else None
    (counted). Gemini's answer, or the lab's own category for a lab it isn't asked about."""
    if not lab.ask_model:
        path = urlparse(entry.url).path
        if lab.any_category_paths and path.startswith(lab.any_category_paths):
            return "research"
        types = dict(lab.type_by_category)
        return next((types[c] for c in entry.categories if c in types), "release")
    try:
        kind = classifier.type_of(entry.title, entry.description)
    except Unavailable as error:
        log.error("%s: %s", lab.source, error)
        counts["Gemini unavailable"] += 1
        return None
    if kind not in ANNOUNCEMENT_TYPES:
        counts[f"Gemini: {kind}"] += 1
        return None
    return kind


def run_lab(lab: Lab, web: Web, day: date, count, classifier: Classifier, run_id: str,
            refresh: bool, counts: Counter) -> tuple[list[Item], list[Chunk], dict]:  # fmt: skip
    """The lab's announcements of the day, their chunks and their types. Raises LabFailed."""
    start, end = day_window(day - LOOKBACK)[0], day_window(day)[1]
    raw = paths.raw_dir(lab.source, day)
    try:
        posts = entries(lab, web, day, start, end, counts, refresh)
        before = shown_before(lab, day)
        items, chunks, types, ingested_at = [], [], {}, datetime.now(UTC)
        for entry in sorted(posts, key=lambda e: e.published_at):
            counts["seen"] += 1
            iid = item_id(lab, entry.url)
            reason = "shown the day before" if iid in before else None
            reason = reason or left_out(
                lab, entry.url, entry.title, entry.categories, entry.description
            )
            if reason:
                counts[reason] += 1
                continue
            kind = type_of(lab, entry, classifier, counts)
            if kind is None:
                continue
            body = entry.body_html if lab.body_in_feed else None
            html = body or fetch(web, entry.url, raw, counts, refresh)
            if html is None:
                continue
            parts = extract.sections(html, entry.title, whole=body is not None)
            if extract.body_chars(parts) < MIN_CHARS:
                counts["under 500 characters"] += 1
                continue
            item = Item(item_id=iid, kind="announcement", source=lab.source, title=entry.title,
                        text=extract.lead(entry.description, parts), url=entry.url,
                        published_at=entry.published_at, ingested_at=ingested_at,
                        run_id=run_id)  # fmt: skip
            items.append(item)
            chunks.extend(chunk_post(item, parts, count, run_id))
            types[iid] = kind
            counts["kept"] += 1
    except (Unreachable, Disallowed, Gone) as error:  # its feed or a page: the lab's site failed
        raise LabFailed(str(error)) from error
    return items, chunks, types


def run_day(day: date, web: Web | None = None, count=None, labs: list[Lab] = LABS,
            refresh: bool = False, classifier: Classifier | None = None) -> list[str]:  # fmt: skip
    """Every lab's day, one lab at a time. Returns what went wrong: the labs that failed, and
    "<lab>: Gemini" for a lab with posts Gemini could not type."""
    run = Run("ingest_announcements", params={"day": day.isoformat(), "labs": {},
              "min_chars": MIN_CHARS, "lookback_days": LOOKBACK.days})  # fmt: skip
    web = web or Web()
    count = count or Tokenizer().count
    classifier = classifier or Classifier()
    failed = []
    for lab in (lab for lab in labs if lab.on):
        counts, started = Counter(), time.monotonic()
        try:
            items, chunks, types = run_lab(lab, web, day, count, classifier, run.run_id, refresh,
                                           counts)  # fmt: skip
        except Exception as error:  # its site, or a page our code can't read: this lab only
            log.exception("%s failed, nothing written for %s", lab.source, day)
            failed.append(lab.source)
            run.params["labs"][lab.source] = {"failed": str(error), **counts}
            continue
        outputs = [paths.items_file(lab.source, day), paths.chunks_file(lab.source, day),
                   paths.figures_file(lab.source, day)]  # fmt: skip
        for output, records in zip(outputs, (items, chunks, [])):
            write_jsonl(output, records)
            run.add_output(output)
        raw = paths.raw_dir(lab.source, day)
        if raw.exists():
            run.add_output(raw)
        seconds = round(time.monotonic() - started, 1)
        run.params["labs"][lab.source] = {**counts, "chunks": len(chunks), "seconds": seconds,
                                          "types": types}  # fmt: skip
        log.info("%s: %s, %d chunks, %.1f s", lab.source, dict(counts), len(chunks), seconds)
        if counts["Gemini unavailable"]:
            failed.append(f"{lab.source}: Gemini")
    web.close()
    run.params["gemini"] = {"model": classify.MODEL, "calls": classifier.calls,
                            "seconds": round(classifier.seconds, 1), **classifier.tokens}  # fmt: skip
    log.info("Gemini: %s", run.params["gemini"])
    log.info("wrote %s", run.save())
    return failed


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one day of the labs' announcements (RUMI_DAY).")
    p.add_argument("--refresh", action="store_true", help="ask the sites again even if saved")
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    failed = run_day(date.fromisoformat(os.environ["RUMI_DAY"]), refresh=parse_args().refresh)
    sys.exit(1 if failed else 0)
