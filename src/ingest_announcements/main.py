"""ingest_announcements: what the AI labs announced in one day -> Items, with their chunks.

Reads:  each lab's RSS feed (or sitemap) and the pages of its new posts (labs.py);
        normalized/items/<lab>/<day before and after>.jsonl, so an item is in one day only
Writes: raw/<lab>/<day>/ (the feeds and pages, unchanged; Gemini's answers),
        normalized/items/<lab>/<day>.jsonl, derived/chunks/<lab>/<day>.jsonl,
        derived/figures/<lab>/<day>.jsonl (empty for now), plus a run manifest

For each lab, one at a time:
1. its feed (or sitemap): the posts published in the day's window (rumi_common/days.py) or in
   the window before, unless the day before already has them (LOOKBACK)
2. leave out what is not an announcement (rules.py), before fetching anything more
3. Gemini reads the title and the feed's summary of each post kept, and answers its type
   (classify.py); only a release, a research result or a policy statement goes on
4. its text, from the feed or its page; a post under MIN_CHARS characters is left out
5. one Item (kind "announcement": its lead as text, its type in AnnouncementDetails) and its
   chunks

A lab that had nothing writes three empty files. A lab that failed writes nothing for the day, so
its files of an earlier run stay: its site failed or refused us, its feed isn't one, Gemini is
down (a customer story shown as news is worse than an announcement that arrives with a later
run), or its new day would lose items the day holds (unless --allow-shrink). The other labs are
written, and the step exits 1 at the end. A day whose day before left no manifest is run, with a
warning: LOOKBACK catches up one missed day.

Saved answers are never replaced: a re-run of a day reads them, and asks only for what is missing.
"""

import argparse
import hashlib
import json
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
from classify import ANNOUNCEMENT_TYPES, Classifier, NoAnswer, Unavailable
from labs import LABS, Lab
from rules import left_out
from rumi_common import paths
from rumi_common.days import day_window
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import AnnouncementDetails, Chunk, Item
from web import Skipped, Web, on_hosts, raw_name

log = logging.getLogger("ingest_announcements")

# Fewer characters of text than this, and the page didn't load or holds no post (Alexandre's
# rule): never summarized from a title.
MIN_CHARS = 500
# A post is looked for in the day's window and the one before: feeds date some posts before they
# appear (Apple and Anthropic give a day, read as midnight UTC; OpenAI rounds to the hour), and a
# day whose lab failed is caught up the next day. What the day before already wrote is skipped.
LOOKBACK = timedelta(days=1)
MAX_ID = 100  # characters in an item id, as the app accepts
SAFE_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")  # a path segment that can stand in an id as it is


class Shrinking(RuntimeError):
    """The new day would lose items the day already holds."""


def item_id(lab: Lab, url: str) -> str | None:
    """The item's id, "<source>:<slug>": the post's path without the lab's id_root, "/" written
    ".". A path whose segments hold other characters ("." or a space, which would make two paths
    one slug), or a slug over MAX_ID, gets a hash of the path. None when the path has no segment
    left (counted, the post skipped). The query string is not part of the id: no lab's posts
    differ only by it, and an address read twice in a run is read once."""
    path = urlparse(url).path.removeprefix(lab.id_root)
    segments = [s for s in path.split("/") if s not in ("", ".", "..")]
    if not segments:
        return None
    slug = ".".join(re.sub(r"[^A-Za-z0-9_-]+", "-", s).strip("-") or "-" for s in segments)
    if (
        not all(SAFE_SEGMENT.fullmatch(s) for s in segments)
        or len(lab.source) + 1 + len(slug) > MAX_ID
    ):
        digest = hashlib.sha256(path.encode()).hexdigest()[:8]
        slug = f"{slug[: MAX_ID - len(lab.source) - 10]}-{digest}"
    return f"{lab.source}:{slug}"


def ids_of(lab: Lab, day: date) -> set[str]:
    file = paths.items_file(lab.source, day)
    return {item.item_id for item in read_jsonl(file, Item)} if file.exists() else set()


def entries(lab: Lab, web: Web, day: date, start: datetime, end: datetime, counts: Counter
            ) -> list[feeds.Entry]:  # fmt: skip
    """The lab's posts published in [start, end)."""
    raw = paths.raw_dir(lab.source, day)
    if not lab.sitemap_paths:
        feed = web.get(lab.url, raw / "feed.xml", lab.sites, feeds.is_feed)
        return [e for e in feeds.rss_entries(feed) if start <= e.published_at < end]
    # No feed: the pages its sitemap says changed since `start`, dated by the page itself.
    found = []
    sitemap = web.get(lab.url, raw / "sitemap.xml", lab.sites, feeds.is_sitemap)
    for url, changed in feeds.sitemap_urls(sitemap):
        path = urlparse(url).path
        posts = path.startswith(lab.sitemap_paths) and not path.startswith(lab.drop_paths)
        if not posts or not changed or changed < start:
            continue
        page = fetch(lab, web, url, raw, counts)
        entry = feeds.page_entry(url, page) if page else None
        if entry is None:
            counts["not a post"] += page is not None
        elif start <= entry.published_at < end:
            found.append(entry)
    return found


def fetch(lab: Lab, web: Web, url: str, raw, counts: Counter) -> bytes | None:
    """A post's page, or None when it is skipped (gone, disallowed, elsewhere, too large):
    counted by reason."""
    try:
        return web.get(url, raw / "pages" / raw_name(url, ".html"), lab.sites)
    except Skipped as skipped:
        counts[skipped.reason] += 1
    return None


class SavedTypes:
    """Gemini's answers, saved under raw/<lab>/<day>/gemini.jsonl like the sites' answers, so a
    re-run of the day gets the same types without asking again. An answer is tied to the model and
    the prompt by classify.PROMPT_ID: after a change, the post is asked again."""

    def __init__(self, raw):
        self.file = raw / "gemini.jsonl"
        lines = self.file.read_text().splitlines() if self.file.exists() else []
        self.types = {self.key(r["url"], r["title"], r["summary"], r.get("prompt")): r["type"]
                      for r in map(json.loads, lines)}  # fmt: skip

    @staticmethod
    def key(url: str, title: str, summary: str, prompt: str | None) -> tuple:
        return url, title, summary, prompt

    def get(self, entry: feeds.Entry) -> str | None:
        return self.types.get(
            self.key(entry.url, entry.title, entry.description, classify.PROMPT_ID)
        )

    def add(self, entry: feeds.Entry, kind: str, note: str = "") -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        line = {"url": entry.url, "title": entry.title, "summary": entry.description,
                "type": kind, "prompt": classify.PROMPT_ID}  # fmt: skip
        with self.file.open("a") as f:
            f.write(json.dumps(line | ({"note": note} if note else {})) + "\n")
        self.types[self.key(entry.url, entry.title, entry.description, classify.PROMPT_ID)] = kind


def type_of(lab: Lab, entry: feeds.Entry, classifier: Classifier, saved: SavedTypes,
            counts: Counter, unanswered: list) -> str | None:  # fmt: skip
    """The post's type if it is an announcement (release, research, policy), else None
    (counted). Gemini's answer (saved, or asked), or the lab's own category for a lab Gemini isn't
    asked about. A post Gemini answers without a type waits in `unanswered` (run_lab decides).
    Raises Unavailable: the lab then writes nothing for the day."""
    if not lab.ask_model:
        path = urlparse(entry.url).path
        if lab.any_category_paths and path.startswith(lab.any_category_paths):
            return "research"
        types = dict(lab.type_by_category)
        return next((types[c] for c in entry.categories if c in types), "release")
    kind = saved.get(entry)
    if kind is None:
        try:
            kind = classifier.type_of(entry.title, entry.description)
        except NoAnswer as error:
            unanswered.append((entry, str(error)))
            return None
        except Unavailable:
            counts["Gemini unavailable"] += 1
            raise
        saved.add(entry, kind)
    if kind not in ANNOUNCEMENT_TYPES:
        counts[f"Gemini: {kind}"] += 1
        return None
    return kind


def settle_unanswered(lab: Lab, unanswered: list, classifier: Classifier, saved: SavedTypes,
                      counts: Counter) -> None:  # fmt: skip
    """Posts Gemini answered without a type. If it typed others in this run, it works: each is
    left out as "other" for good (saved, counted, logged with its address), so one post can't
    fail its lab every day. If it typed none, it is taken to be down: Unavailable."""
    if not unanswered:
        return
    if not classifier.calls:
        counts["Gemini unavailable"] += len(unanswered)
        raise Unavailable(f"Gemini typed no post of this run ({len(unanswered)} without a type)")
    for entry, why in unanswered:
        log.warning("%s: left out, %s: %s", lab.source, why, entry.url)
        saved.add(entry, "other", note=why)
        counts["Gemini: no answer"] += 1


def run_lab(lab: Lab, web: Web, day: date, count, classifier: Classifier, run_id: str,
            counts: Counter) -> tuple[list[Item], list[Chunk]]:  # fmt: skip
    """The lab's announcements of the day and their chunks. Raises on anything that fails the
    lab: its site (Unreachable), its feed (NotAFeed), Gemini (Unavailable)."""
    start, end = day_window(day - LOOKBACK)[0], day_window(day)[1]
    raw = paths.raw_dir(lab.source, day)
    posts = entries(lab, web, day, start, end, counts)
    before, after = ids_of(lab, day - LOOKBACK), ids_of(lab, day + LOOKBACK)
    saved, read, unanswered = SavedTypes(raw), set(), []
    items, chunks, ingested_at = [], [], datetime.now(UTC)
    for entry in sorted(posts, key=lambda e: e.published_at):
        counts["seen"] += 1
        iid = item_id(lab, entry.url) if on_hosts(entry.url, lab.sites) else None
        if iid is None:  # not https on the lab's own site (a link elsewhere), or no path
            counts["other site" if not on_hosts(entry.url, lab.sites) else "no id"] += 1
            continue
        if iid in read:  # the same address twice in the feed
            counts["repeated"] += 1
            continue
        read.add(iid)
        reason = "shown the day before" if iid in before else None
        reason = reason or ("shown the day after" if iid in after else None)
        reason = reason or left_out(lab, entry.url, entry.title, entry.categories,
                                    entry.description)  # fmt: skip
        if reason:
            counts[reason] += 1
            continue
        kind = type_of(lab, entry, classifier, saved, counts, unanswered)
        if kind is None:
            continue
        body = entry.body_html if lab.body_in_feed else None
        html = body or fetch(lab, web, entry.url, raw, counts)
        if html is None:
            continue
        parts = extract.sections(html, entry.title, whole=body is not None)
        if extract.body_chars(parts) < MIN_CHARS:
            counts["under 500 characters"] += 1
            continue
        item = Item(item_id=iid, kind="announcement", source=lab.source, title=entry.title,
                    text=extract.lead(entry.description, parts), url=entry.url,
                    published_at=entry.published_at, ingested_at=ingested_at,
                    details=AnnouncementDetails(type=kind), run_id=run_id)  # fmt: skip
        items.append(item)
        chunks.extend(chunk_post(item, parts, count, run_id))
        counts["kept"] += 1
    settle_unanswered(lab, unanswered, classifier, saved, counts)
    return items, chunks


def run_day(day: date, web: Web | None = None, count=None, labs: list[Lab] = LABS,
            classifier: Classifier | None = None, allow_shrink: bool = False) -> list[str]:  # fmt: skip
    """Every lab's day, one lab at a time. Returns the labs that failed: they wrote nothing. A
    lab whose new day would lose items its day already holds fails too, unless allow_shrink: a
    re-run (an empty answer, a post gone from a feed) never empties a loaded day by accident."""
    run = Run("ingest_announcements", params={"day": day.isoformat(), "labs": {},
              "min_chars": MIN_CHARS, "lookback_days": LOOKBACK.days})  # fmt: skip
    web = web or Web()
    count = count or Tokenizer().count
    classifier = classifier or Classifier()
    failed = []
    for lab in (lab for lab in labs if lab.on):
        counts, started = Counter(), time.monotonic()
        try:
            items, chunks = run_lab(lab, web, day, count, classifier, run.run_id, counts)
            lost = ids_of(lab, day) - {item.item_id for item in items}
            if lost and not allow_shrink:
                raise Shrinking(f"would remove {len(lost)} item(s) the day holds: "
                                f"{sorted(lost)[:3]}; run with --allow-shrink to mean it")  # fmt: skip
        except Exception as error:  # its site, its feed, Gemini, or a page our code can't read
            log.exception("%s failed, nothing written for %s", lab.source, day)
            failed.append(lab.source)
            run.params["labs"][lab.source] = {"failed": f"{type(error).__name__}: {error}",
                                              **counts}  # fmt: skip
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
        run.params["labs"][lab.source] = {**counts, "chunks": len(chunks), "seconds": seconds}
        log.info("%s: %s, %d chunks, %.1f s", lab.source, dict(counts), len(chunks), seconds)
    web.close()
    run.params["gemini"] = {"model": classify.MODEL, "calls": classifier.calls,
                            "failed calls": classifier.failures,
                            "seconds": round(classifier.seconds, 1), **classifier.tokens}  # fmt: skip
    log.info("Gemini: %s", run.params["gemini"])
    log.info("wrote %s", run.save())
    return failed


def previous_day_ran(day: date) -> bool:
    """True if a run of the day before left a manifest that can be read (even with labs that
    failed: this day's window before catches them up)."""
    folder, previous = paths.data_dir() / "manifests" / "ingest_announcements", str(day - LOOKBACK)
    for manifest in folder.glob("*.json"):
        try:
            if json.loads(manifest.read_text())["params"]["day"] == previous:
                return True
        except (OSError, ValueError, KeyError, TypeError):  # cut short or not ours: as if missing
            continue
    return False


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Fetch one day of the labs' announcements (RUMI_DAY).")
    p.add_argument("--allow-shrink", action="store_true",
                   help="let a lab's day lose items it already holds")  # fmt: skip
    args = p.parse_args(argv)
    day = date.fromisoformat(os.environ["RUMI_DAY"])
    if not previous_day_ran(day):
        log.warning("%s has no manifest: one missed day is caught up, the posts of more are missed "
                    "unless those days are run", day - LOOKBACK)  # fmt: skip
    return 1 if run_day(day, allow_shrink=args.allow_shrink) else 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    sys.exit(main())
