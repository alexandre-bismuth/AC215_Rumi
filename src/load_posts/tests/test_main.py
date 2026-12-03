"""load_posts on three made-up sources: Hacker News stories, a lab's blog and a review site.
Only "hn" exists today: the other two show that a new source is loaded with no change here.

The tests that load into Postgres are skipped unless TEST_DATABASE_URL is set (CI sets it):
    docker run --rm -d -p 5433:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:0.8.5-pg17
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres uv run pytest
Everything is created in its own schema, dropped at the end.
"""

import json
import os
from datetime import UTC, date, datetime

import main
import psycopg
import pytest
from psycopg.rows import dict_row
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Item, ItemLink, PaperDetails, PostDetails

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
needs_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
DAY = date(2026, 10, 9)
NOW = datetime(2026, 10, 9, 12, tzinfo=UTC)
PAPER = "arxiv:2610.00001"


def item(item_id: str, kind: str, details=None, **changes) -> Item:
    fields = {"item_id": item_id, "kind": kind, "source": item_id.split(":")[0], "title": "A title",
              "text": "", "url": f"https://example.com/{item_id}", "published_at": NOW,
              "ingested_at": NOW, "details": details, "run_id": "a-source-run"}  # fmt: skip
    return Item(**(fields | changes))


def link(src: str, relation: str = "discusses", method: str = "url") -> ItemLink:
    return ItemLink(src_item=src, dst_item=PAPER, relation=relation, method=method, confidence=1,
                    run_id="a-source-run")  # fmt: skip


def write_source(source: str, items: list[Item], links: list[ItemLink] | None = None) -> None:
    write_jsonl(paths.items_file(source, DAY), items)
    if links is not None:
        write_jsonl(paths.links_file(source, DAY), links)


@pytest.fixture(autouse=True)
def three_sources(tmp_path, monkeypatch):
    """A day as the sources leave it: the papers, two stories, a blog post and a review."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    paper = PaperDetails(authors=["A. Author"], categories=["cs.CL"], primary_category="cs.CL",
                         version=1, updated_at=NOW, fulltext_format="html", license=None)  # fmt: skip
    write_source("arxiv", [item(PAPER, "paper", paper)])
    story = PostDetails(author="pg", points=42, comments=7, fetched_at=NOW,
                        discussion_url="https://news.ycombinator.com/item?id=1")  # fmt: skip
    write_source("hn", [item("hn:1", "post", story), item("hn:2", "post", story)],
                 [link("hn:1"), link("hn:2", method="title")])  # fmt: skip
    # A blog has no points or comments, and this one names no author.
    write_source("labblog", [item("labblog:our-new-model", "webpage")],
                 [link("labblog:our-new-model")])  # fmt: skip
    review = PostDetails(author="Reviewer 2", points=None, comments=None, fetched_at=NOW,
                         discussion_url="https://reviews.example.com/1")  # fmt: skip
    write_source("reviews", [item("reviews:1", "review", review)],
                 [link("reviews:1", relation="reviews", method="native")])  # fmt: skip


def test_a_days_sources_are_found_from_its_files():
    assert paths.item_sources(DAY) == ["arxiv", "hn", "labblog", "reviews"]
    assert paths.item_sources(date(2026, 10, 10)) == []


def test_papers_and_announcements_are_not_posts():
    assert main.read_source("arxiv", DAY, Run("load_posts", {})) == ([], [])
    # A lab's announcement has its own page, like a paper; a story about it is a post.
    write_source("labnews", [item("labnews:new-model", "announcement")])
    assert main.read_source("labnews", DAY, Run("load_posts", {})) == ([], [])


def test_a_source_gives_its_posts_and_their_links():
    run = Run("load_posts", {})
    posts, links = main.read_source("hn", DAY, run)
    assert [p.item_id for p in posts] == ["hn:1", "hn:2"]
    assert [(lk.src_item, lk.method) for lk in links] == [("hn:1", "url"), ("hn:2", "title")]
    assert [i["path"] for i in run.inputs] == ["normalized/items/hn/2026-10-09.jsonl",
                                               "derived/links/hn/2026-10-09.jsonl"]  # fmt: skip


def test_a_source_without_a_links_file_gives_no_links():
    paths.links_file("labblog", DAY).unlink()
    posts, links = main.read_source("labblog", DAY, Run("load_posts", {}))
    assert [p.item_id for p in posts] == ["labblog:our-new-model"] and links == []


def test_a_link_from_anything_but_the_days_posts_is_left_out():
    write_source("hn", [item("hn:1", "post")], [link("hn:1"), link("hn:999")])
    _, links = main.read_source("hn", DAY, Run("load_posts", {}))
    assert [lk.src_item for lk in links] == ["hn:1"]


def test_posts_filed_under_another_source_are_refused():
    write_source("hn", [item("labblog:1", "webpage")])
    with pytest.raises(ValueError, match="another source"):
        main.read_source("hn", DAY, Run("load_posts", {}))
    # The right source's name on another source's id: loading it would replace that source's post.
    write_source("labblog", [item("hn:1", "webpage", source="labblog")])
    with pytest.raises(ValueError, match="another source"):
        main.read_source("labblog", DAY, Run("load_posts", {}))


def test_a_day_no_source_wrote_is_an_error_not_an_empty_load(monkeypatch):
    monkeypatch.setattr(main, "connect", Recorder)
    with pytest.raises(ValueError, match="no source wrote items for 2030-01-01"):
        main.run_day(date(2030, 1, 1))


def test_the_step_exits_with_an_error_when_a_source_isnt_loaded(monkeypatch):
    monkeypatch.setenv("RUMI_DAY", DAY.isoformat())
    monkeypatch.setattr(main, "connect", Recorder)
    main.main()  # every source loads: no exit
    paths.items_file("labblog", DAY).write_text('{"not": "an item"}\n')
    with pytest.raises(SystemExit, match="not loaded: labblog"):
        main.main()


def test_a_post_row_keeps_its_details_or_none():
    blog = main.post_row(item("labblog:1", "webpage"), DAY, "run")
    assert blog[:4] == ("labblog:1", DAY, "labblog", "webpage") and blog[8].obj == {}
    review = PostDetails(author=None, points=None, comments=3, fetched_at=NOW,
                         discussion_url="https://reviews.example.com/1")  # fmt: skip
    assert main.post_row(item("reviews:1", "review", review), DAY, "run")[8].obj["comments"] == 3


class Recorder:
    """A connection that only keeps what it is asked: the run's steps, checked with no database."""

    def __init__(self):
        self.statements = []

    def execute(self, sql, params=None):
        self.statements.append((sql.split("(")[0].strip(), params))

    def executemany(self, sql, rows):
        self.statements.append((sql.split("(")[0].strip(), len(rows)))

    def commit(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    cursor = transaction = __enter__  # `with conn.transaction(), conn.cursor() as cur`


def test_a_run_replaces_each_source_in_turn_and_reports_the_broken_one(monkeypatch, tmp_path):
    paths.items_file("labblog", DAY).write_text('{"not": "an item"}\n')  # doesn't fit Item
    recorder = Recorder()
    monkeypatch.setattr(main, "connect", lambda: recorder)
    assert main.run_day(DAY) == ["labblog"]
    replaced = [params[:2] for sql, params in recorder.statements if sql.startswith("DELETE")]
    assert replaced == [(DAY, "arxiv"), (DAY, "hn"), (DAY, "reviews")]
    inserts = [s for s in recorder.statements if s[0].startswith("INSERT")]
    assert inserts == [("INSERT INTO posts", 0), ("INSERT INTO item_links", 0),  # arxiv: papers
                       ("INSERT INTO posts", 2), ("INSERT INTO item_links", 2),  # hn
                       ("INSERT INTO posts", 1), ("INSERT INTO item_links", 1)]  # reviews  # fmt: skip
    (manifest_file,) = tmp_path.glob("manifests/load_posts/*.json")
    assert json.loads(manifest_file.read_text())["params"]["failed"] == ["labblog"]


@pytest.fixture
def db(monkeypatch):
    """The test database, in a schema of its own that main.connect() also uses."""
    options = "-c search_path=load_posts_test"
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS load_posts_test CASCADE; CREATE SCHEMA load_posts_test")
    monkeypatch.setattr(
        main, "connect", lambda: psycopg.connect(TEST_DATABASE_URL, options=options)
    )
    with psycopg.connect(TEST_DATABASE_URL, options=options, row_factory=dict_row) as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA load_posts_test CASCADE")


def posts_in(db) -> list[tuple]:
    rows = db.execute("SELECT post_id, source, kind, details FROM posts ORDER BY post_id")
    return [(r["post_id"], r["source"], r["kind"], r["details"].get("points")) for r in rows]


def links_in(db) -> list[tuple]:
    rows = db.execute("SELECT src_item, relation, method FROM item_links ORDER BY src_item")
    return [tuple(r.values()) for r in rows]


@needs_db
def test_every_sources_posts_are_loaded_and_no_paper(db, tmp_path):
    assert main.run_day(DAY) == []
    assert posts_in(db) == [("hn:1", "hn", "post", 42), ("hn:2", "hn", "post", 42),
                            ("labblog:our-new-model", "labblog", "webpage", None),
                            ("reviews:1", "reviews", "review", None)]  # fmt: skip
    assert links_in(db) == [("hn:1", "discusses", "url"), ("hn:2", "discusses", "title"),
                            ("labblog:our-new-model", "discusses", "url"),
                            ("reviews:1", "reviews", "native")]  # fmt: skip
    # What the paper page will ask: the posts about one paper.
    about = db.execute("SELECT src_item FROM item_links WHERE dst_item = %s", (PAPER,)).fetchall()
    assert len(about) == 4

    (manifest_file,) = tmp_path.glob("manifests/load_posts/*.json")
    manifest = json.loads(manifest_file.read_text())
    assert manifest["params"] == {"day": "2026-10-09", "failed": [],
                                  "posts_by_source": {"hn": 2, "labblog": 1, "reviews": 1}}  # fmt: skip
    assert manifest["outputs"] == [{"table": "posts", "records": 4},
                                   {"table": "item_links", "records": 4}]  # fmt: skip
    run_ids = {r["run_id"] for r in db.execute("SELECT run_id FROM posts")}
    assert run_ids == {manifest_file.stem}


@needs_db
def test_running_a_day_again_replaces_it(db):
    main.run_day(DAY)
    # The story's points moved, the second story is gone, and it no longer links anything.
    story = PostDetails(author="pg", points=99, comments=7, fetched_at=NOW,
                        discussion_url="https://news.ycombinator.com/item?id=1")  # fmt: skip
    write_source("hn", [item("hn:1", "post", story)], [])
    assert main.run_day(DAY) == []
    assert [p for p in posts_in(db) if p[1] == "hn"] == [("hn:1", "hn", "post", 99)]
    assert [lk[0] for lk in links_in(db)] == ["labblog:our-new-model", "reviews:1"]


@needs_db
def test_a_post_filed_again_under_a_later_day_moves_there(db):
    main.run_day(DAY)
    later = date(2026, 10, 10)
    write_jsonl(paths.items_file("hn", later), [item("hn:1", "post")])
    assert main.run_day(later) == []
    days = db.execute("SELECT day FROM posts WHERE post_id = 'hn:1'").fetchall()
    assert [r["day"] for r in days] == [later]


@needs_db
def test_a_source_the_database_refuses_doesnt_stop_the_ones_after_it(db):
    main.run_day(DAY)
    # "hn" comes before "labblog" and "reviews": its rows are refused (the same link twice), on
    # the connection the two others then use.
    write_source("hn", [item("hn:9", "post")], [link("hn:9"), link("hn:9")])
    write_source("labblog", [item("labblog:next", "webpage")], [link("labblog:next")])
    assert main.run_day(DAY) == ["hn"]
    assert [p[0] for p in posts_in(db)] == ["hn:1", "hn:2", "labblog:next", "reviews:1"]


@needs_db
def test_a_broken_source_keeps_no_other_source_out(db):
    main.run_day(DAY)
    paths.items_file("labblog", DAY).write_text('{"not": "an item"}\n')  # doesn't fit Item
    write_source("reviews", [item("reviews:1", "review")],
                 [link("reviews:1"), link("reviews:1")])  # the same link twice  # fmt: skip
    write_source("hn", [item("hn:3", "post")], [link("hn:3")])
    assert main.run_day(DAY) == ["labblog", "reviews"]
    # hn's new day is in; the two broken sources keep what they had.
    assert [p[0] for p in posts_in(db)] == ["hn:3", "labblog:our-new-model", "reviews:1"]
    assert [lk[0] for lk in links_in(db)] == ["hn:3", "labblog:our-new-model", "reviews:1"]
