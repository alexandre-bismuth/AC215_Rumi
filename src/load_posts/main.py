"""load_posts: a day's posts about papers, from every source, into Postgres.

Reads:  normalized/items/<source>/<day>.jsonl and derived/links/<source>/<day>.jsonl, for every
        source that wrote items that day
Writes: the posts and item_links tables in Postgres, plus a run manifest

A post is a pointer to an item that has its own page: a Hacker News story or a review about a
paper or an announcement. A new source needs no change here: it writes the two files, and this
step loads them. The papers and announcements themselves (STANDALONE_KINDS) are skipped: they
are not posts.

Re-running a day replaces each source's posts of that day, and their links, in one transaction.
One source's bad file doesn't keep the others' posts out: the run loads the rest, then fails.
"""

import logging
import os
import sys
from datetime import date
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb
from rumi_common import paths
from rumi_common.jsonl import read_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import STANDALONE_KINDS, Item, ItemLink

log = logging.getLogger("load_posts")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://rumi@db:5432/rumi")  # no password
# The password is a file in ../secrets, mounted at /secrets (as index).
PASSWORD_FILE = os.environ.get("POSTGRES_PASSWORD_FILE", "/secrets/postgres_password")

SCHEMA = """
-- One row per post, from any source: a pointer to a paper or an announcement, never one itself.
-- Those are in items, the one place each is described; index replaces it a day at a time.
CREATE TABLE IF NOT EXISTS posts (
    post_id      text PRIMARY KEY,         -- "hn:45000001"
    day          date NOT NULL,            -- the pipeline day it came from; a re-run replaces it
    source       text NOT NULL,            -- "hn"
    kind         text NOT NULL,            -- post, review, comment or webpage: never standalone
    title        text NOT NULL,
    text         text NOT NULL,            -- the post's own text; empty for a bare link
    url          text NOT NULL,            -- what it links to; its own page when it links nowhere
    published_at timestamptz NOT NULL,
    details      jsonb NOT NULL,           -- author, points, ... as in the Item record; {} if none
    run_id       text NOT NULL
);
CREATE INDEX IF NOT EXISTS posts_day ON posts (day, source);

-- Which items a post is about. dst_item has no foreign key: a link can name a paper we don't
-- have, and index deletes and reloads a day's papers.
CREATE TABLE IF NOT EXISTS item_links (
    src_item   text NOT NULL REFERENCES posts ON DELETE CASCADE,
    dst_item   text NOT NULL,              -- "arxiv:2610.13672"
    relation   text NOT NULL,              -- discusses, reviews, ... as in the ItemLink record
    method     text NOT NULL,              -- how it was found: url, id_in_text, title, native
    confidence real NOT NULL,
    run_id     text NOT NULL,
    PRIMARY KEY (src_item, dst_item, relation)
);
-- The paper page asks which posts are about one paper.
CREATE INDEX IF NOT EXISTS item_links_dst ON item_links (dst_item);
"""


def connect() -> psycopg.Connection:
    return psycopg.connect(DATABASE_URL, password=Path(PASSWORD_FILE).read_text().strip())


def read_source(source: str, day: date, run: Run) -> tuple[list[Item], list[ItemLink]]:
    """One source's posts of the day and the links they make. Papers and announcements are left
    out (they aren't posts), and so is a link from anything but one of these posts."""
    items_file, links_file = paths.items_file(source, day), paths.links_file(source, day)
    run.add_input(items_file)
    posts = [item for item in read_jsonl(items_file, Item) if item.kind not in STANDALONE_KINDS]
    # A re-run finds a source's old rows by its folder's name, and replaces posts by id: a post
    # filed here under another source's name or id could delete that source's rows.
    if any(post.source != source or not post.item_id.startswith(f"{source}:") for post in posts):
        raise ValueError(f"{items_file} holds posts of another source than {source}")
    links = []
    if links_file.exists():  # a source may link nothing that day
        run.add_input(links_file)
        post_ids = {post.item_id for post in posts}
        all_links = read_jsonl(links_file, ItemLink)
        links = [link for link in all_links if link.src_item in post_ids]
        if len(links) < len(all_links):
            log.warning("%s: %d links left out, not from one of the day's posts",
                        source, len(all_links) - len(links))  # fmt: skip
    return posts, links


def post_row(post: Item, day: date, run_id: str) -> tuple:
    details = post.details.model_dump(mode="json") if post.details else {}
    return (post.item_id, day, post.source, post.kind, post.title, post.text, post.url,
            post.published_at, Jsonb(details), run_id)  # fmt: skip


def load(conn: psycopg.Connection, source: str, day: date, posts: list[Item],
         links: list[ItemLink], run_id: str) -> None:  # fmt: skip
    """Replace the source's posts of the day and their links. One transaction: readers see the
    old ones or the new ones, never half."""
    with conn.transaction(), conn.cursor() as cur:
        # The source's day (re-runs), and any of these posts loaded under another day. Their
        # links go with them (ON DELETE CASCADE).
        cur.execute("DELETE FROM posts WHERE (day = %s AND source = %s) OR post_id = ANY(%s)",
                    (day, source, [post.item_id for post in posts]))  # fmt: skip
        cur.executemany(
            "INSERT INTO posts (post_id, day, source, kind, title, text, url, published_at,"
            " details, run_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            [post_row(post, day, run_id) for post in posts],
        )
        cur.executemany(
            "INSERT INTO item_links (src_item, dst_item, relation, method, confidence, run_id)"
            " VALUES (%s, %s, %s, %s, %s, %s)",
            [(link.src_item, link.dst_item, link.relation, link.method, link.confidence, run_id)
             for link in links],
        )  # fmt: skip


def run_day(day: date) -> list[str]:
    """Load the day's posts of every source. Returns the sources that couldn't be loaded."""
    sources = paths.item_sources(day)
    if not sources:  # even a day without posts has its papers' file: this is a wrong RUMI_DAY
        raise ValueError(f"no source wrote items for {day}")
    run = Run("load_posts", params={"day": day.isoformat()})
    loaded, failed, n_posts, n_links = {}, [], 0, 0
    with connect() as conn:
        conn.execute(SCHEMA)
        conn.commit()
        for source in sources:
            try:
                posts, links = read_source(source, day, run)
                load(conn, source, day, posts, links, run.run_id)
            # A record that doesn't fit its schema (pydantic's error is a ValueError), or rows the
            # database refuses, e.g. the same link twice. The source's old rows stay.
            except (ValueError, psycopg.Error) as error:
                log.error("%s not loaded: %s", source, error)
                failed.append(source)
                continue
            if posts:
                loaded[source] = len(posts)
                log.info("%s: %d posts, %d links", source, len(posts), len(links))
            n_posts, n_links = n_posts + len(posts), n_links + len(links)

    run.params["posts_by_source"], run.params["failed"] = loaded, failed
    # The outputs are database rows, not files: each row carries this run's run_id.
    run.outputs.append({"table": "posts", "records": n_posts})
    run.outputs.append({"table": "item_links", "records": n_links})
    log.info("loaded %d posts and %d links for %s; wrote %s", n_posts, n_links, day, run.save())
    return failed


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    not_loaded = run_day(date.fromisoformat(os.environ["RUMI_DAY"]))  # the day, from .env
    if not_loaded:
        sys.exit(f"not loaded: {', '.join(not_loaded)}")  # exit code 1, so the run shows as failed


if __name__ == "__main__":
    main()
