"""Tests for an item's discussion (paper.py) on a real Postgres: its posts, and the summary Gemini
writes once from them, charged to the platform.

Skipped unless TEST_DATABASE_URL is set (test_search_sql.py's docstring shows how to start a
database). Everything is created in its own schema, dropped at the end.
"""

import json
import os
import uuid

import home
import invites
import llm
import paper
import psycopg
import pytest
import search
import search_client
from fastapi.testclient import TestClient
from main import app
from models import Item
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
ITEM = "arxiv:2699.00001"  # an id no real data has, should public hold posts

# load_posts' tables, with the columns paper.py reads.
POSTS = """
CREATE TABLE posts (
    post_id text PRIMARY KEY, source text NOT NULL, kind text NOT NULL, title text NOT NULL,
    text text NOT NULL, url text NOT NULL, published_at timestamptz NOT NULL,
    details jsonb NOT NULL
);
CREATE TABLE item_links (
    src_item text NOT NULL REFERENCES posts ON DELETE CASCADE, dst_item text NOT NULL,
    relation text NOT NULL, PRIMARY KEY (src_item, dst_item, relation)
);
"""


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    options = "-c search_path=discussion_test,public"
    return psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=options
    )


@pytest.fixture
def db(monkeypatch):
    """The test schema with the API's tables, an item, and Gemini on for the platform."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS discussion_test CASCADE")
        conn.execute("CREATE SCHEMA discussion_test")
    monkeypatch.setattr(search, "connect", connect)
    item = Item(id=ITEM, section="relevant", category="cs.AI", title="Harness^2", authors=[],
                summary="", description="", abstract="A.", kind="paper", source="arxiv",
                url="https://arxiv.org/abs/2699.00001")  # fmt: skip
    monkeypatch.setattr(search_client, "get_items", lambda ids: [item] if ids == [ITEM] else [])
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    with TestClient(app):  # its startup creates the API's tables
        pass
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA discussion_test CASCADE")


def add_post(db, post_id, text="", points=0, author=None, at="2026-10-12T10:00:00Z", item=ITEM,
             **details):  # fmt: skip
    """A post about an item (ITEM by default), as load_posts writes it."""
    if db.execute("SELECT to_regclass('discussion_test.posts') AS t").fetchone()["t"] is None:
        db.execute(POSTS)
    source = post_id.split(":")[0]
    page = details.pop("page", f"https://example.com/{post_id}")
    details = {"author": author, "points": points, "comments": 0, "discussion_url": page} | details
    db.execute("INSERT INTO posts VALUES (%s, %s, 'post', '', %s, %s, %s, %s)",
               (post_id, source, text, f"https://arxiv.org/abs/{ITEM[6:]}", at, Jsonb(details)))  # fmt: skip
    db.execute("INSERT INTO item_links VALUES (%s, %s, 'discusses')", (post_id, item))


def answering(*answers):
    """Gemini replaced: each call returns the next answer (a summary, or raw text) and is kept."""
    calls, left = [], list(answers)

    def generate(use, contents, **kwargs):
        calls.append({"use": use, "sent": json.loads(contents), **kwargs})
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if answer.startswith("{") else json.dumps({"summary": answer})

    return calls, generate


def two_readers(db):
    add_post(db, "bluesky:a", "An excellent paper.", points=3, author="ada.bsky.social")
    add_post(db, "bluesky:b", "Mine grew to 38k. Untested.", points=9, author="bob.bsky.social")


def test_no_posts_table_and_no_posts_are_an_empty_discussion(db, monkeypatch):
    client = TestClient(app)
    empty = {"summary": None, "pending": False, "posts": []}
    # Only the test schema, so a posts table in public (a loaded database) can't stand in for it.
    alone = "-c search_path=discussion_test"
    monkeypatch.setattr(search, "connect", lambda: psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=alone))  # fmt: skip
    assert client.get(f"/items/{ITEM}/discussion").json() == empty
    monkeypatch.setattr(search, "connect", connect)
    add_post(db, "hn:1")
    db.execute("DELETE FROM posts")
    assert client.get(f"/items/{ITEM}/discussion").json() == empty


def test_posts_come_most_liked_first_then_newest_each_once(db):
    add_post(db, "hn:1", points=None, page="https://news.ycombinator.com/item?id=1")
    add_post(db, "bluesky:old", "Old.", points=5, at="2026-10-10T00:00:00Z")
    add_post(db, "bluesky:new", "New.", points=5, at="2026-10-11T00:00:00Z")
    db.execute("INSERT INTO item_links VALUES ('bluesky:new', %s, 'reviews')", (ITEM,))
    posts = TestClient(app).get(f"/items/{ITEM}/discussion").json()["posts"]
    assert [p["id"] for p in posts] == ["bluesky:new", "bluesky:old", "hn:1"]
    hn = posts[2]
    assert (hn["source_name"], hn["url"], hn["points"], hn["author"]) == (
        "Hacker News", "https://news.ycombinator.com/item?id=1", None, None)  # fmt: skip
    assert set(hn) == {"id", "source", "source_name", "title", "text", "url", "author", "points",
                       "comments", "published_at"}  # fmt: skip


def test_a_summary_is_written_once_for_the_platform_then_shown(db, monkeypatch):
    two_readers(db)
    calls, generate = answering("One reader calls it excellent; another tried it.")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    assert client.get(f"/items/{ITEM}/discussion").json()["pending"] is True
    after = client.post(f"/items/{ITEM}/discussion").json()
    assert after["summary"] == "One reader calls it excellent; another tried it."
    assert after["pending"] is False
    [call] = calls
    assert call["user_id"] == invites.PLATFORM and call["system"] == paper.DISCUSSION_PROMPT
    # The posts go as data, most liked first, with a number per writer instead of their name.
    assert call["sent"]["title"] == "Harness^2"
    assert [(p["post"], p["writer"], p["text"]) for p in call["sent"]["posts"]] == [
        (1, 1, "Mine grew to 38k. Untested."), (2, 2, "An excellent paper.")]  # fmt: skip
    assert "bob" not in json.dumps(call["sent"])
    # Read by everyone after: no second call.
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] == after["summary"]
    assert len(calls) == 1
    assert db.execute("SELECT count(*) AS n FROM item_text_claims").fetchone()["n"] == 0


def test_one_persons_words_get_no_summary(db, monkeypatch):
    add_post(db, "bluesky:a", "Thread 1/2.", author="ada")
    add_post(db, "bluesky:b", "Thread 2/2.", author="ada")
    add_post(db, "hn:1", points=200)  # a bare link: no words
    calls, generate = answering("Never asked.")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    assert client.get(f"/items/{ITEM}/discussion").json()["pending"] is False
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] is None
    assert calls == []


def test_a_post_added_or_deleted_means_a_new_summary_likes_alone_do_not(db, monkeypatch):
    two_readers(db)
    calls, generate = answering("First.", "Second.", "Third.")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    client.post(f"/items/{ITEM}/discussion")
    db.execute("UPDATE posts SET details = details || '{\"points\": 50}'")
    assert client.get(f"/items/{ITEM}/discussion").json()["summary"] == "First."
    add_post(db, "bluesky:c", "A question?", author="cy")
    added = client.get(f"/items/{ITEM}/discussion").json()
    assert (added["summary"], added["pending"]) == (None, True)  # the old one is not shown
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] == "Second."
    db.execute("DELETE FROM posts WHERE post_id = 'bluesky:c'")  # deleted by its author
    assert client.get(f"/items/{ITEM}/discussion").json()["summary"] is None
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] == "Third."
    assert len(calls) == 3


def test_no_reaction_is_kept_as_none_and_not_asked_again(db, monkeypatch):
    two_readers(db)
    calls, generate = answering("")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    client.post(f"/items/{ITEM}/discussion")
    assert client.get(f"/items/{ITEM}/discussion").json() | {"posts": []} == {
        "summary": None, "pending": False, "posts": []}  # fmt: skip
    client.post(f"/items/{ITEM}/discussion")
    assert len(calls) == 1


def test_rejected_answers_stop_after_two_until_the_posts_change(db, monkeypatch):
    two_readers(db)
    calls, generate = answering("{not json", '{"summary": "' + "x" * 701 + '"}', "Fine.")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    for _ in range(3):
        client.post(f"/items/{ITEM}/discussion")
    assert len(calls) == home.TEXT_TRIES
    assert client.get(f"/items/{ITEM}/discussion").json()["pending"] is False
    add_post(db, "bluesky:c", "New words.", author="cy")  # new posts may be tried again
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] == "Fine."


def test_gemini_down_or_off_counts_no_failure(db, monkeypatch):
    two_readers(db)
    down = home.GEMINI_ERRORS[1]("down")
    calls, generate = answering(down, llm.NotAllowed("used_up"), "Back.")
    monkeypatch.setattr(llm, "generate", generate)
    client = TestClient(app)
    client.post(f"/items/{ITEM}/discussion")
    client.post(f"/items/{ITEM}/discussion")
    assert db.execute("SELECT count(*) AS n FROM item_text_failures").fetchone()["n"] == 0
    assert client.post(f"/items/{ITEM}/discussion").json()["summary"] == "Back."
    assert len(calls) == 3


def test_a_summary_another_call_is_writing_is_not_paid_twice(db, monkeypatch):
    two_readers(db)
    calls, generate = answering("Never asked.")
    monkeypatch.setattr(llm, "generate", generate)
    assert home.claim([f"discussion:{ITEM}"], uuid.uuid4())  # another copy of the API, mid-call
    paper.write_summary(ITEM)
    paper.write_summary("arxiv:unknown")  # not an item: nothing to write about
    assert calls == []


def test_a_summary_written_meanwhile_is_not_written_again(db, monkeypatch):
    two_readers(db)
    ids = ["bluesky:a", "bluesky:b"]
    calls, generate = answering("Never asked.")
    monkeypatch.setattr(llm, "generate", generate)
    real = paper.stored_summary

    def stored(item_id, post_ids):  # another call kept its summary just before this one claimed
        db.execute(paper.STORE_SQL, (ITEM, "Theirs.", ids, "m"))
        return real(item_id, post_ids)

    monkeypatch.setattr(paper, "stored_summary", stored)
    paper.write_summary(ITEM)
    assert calls == []


def test_pending_asks_whether_the_platform_may_call_gemini(db, monkeypatch):
    two_readers(db)
    asked = []
    monkeypatch.setattr(
        llm, "available", lambda use, user_id=None: asked.append((use, user_id)) or False
    )
    assert TestClient(app).get(f"/items/{ITEM}/discussion").json()["pending"] is False
    assert asked == [("suggest", invites.PLATFORM)]


def test_posts_about_no_known_item_get_no_summary(db, monkeypatch):
    add_post(db, "bluesky:a", "Great.", author="ada", item="arxiv:2699.00002")
    add_post(db, "bluesky:b", "Doubtful.", author="bob", item="arxiv:2699.00002")
    calls, generate = answering("Never asked.")
    monkeypatch.setattr(llm, "generate", generate)
    TestClient(app).post("/items/arxiv:2699.00002/discussion")
    assert calls == []


def test_gemini_gets_the_most_liked_posts_each_cut_short(db):
    posts = [paper.Post(id=f"bluesky:{n}", source="bluesky", source_name="Bluesky", title="",
                        text="x" * 2_000, url="https://bsky.app", author=f"a{n}", points=None,
                        comments=None, published_at="2026-10-12T10:00:00Z")
             for n in range(paper.POSTS_SENT + 1)]  # fmt: skip
    sent = json.loads(paper.prompt("T", posts))["posts"]
    assert len(sent) == paper.POSTS_SENT
    assert {len(p["text"]) for p in sent} == {paper.POST_CHARS}


def test_posts_are_read_once_the_summary_is_claimed(db, monkeypatch):
    """A post loaded while another request waited for the claim is in the summary it writes."""
    two_readers(db)
    calls, generate = answering("Fresh.")
    monkeypatch.setattr(llm, "generate", generate)
    claim = home.claim

    def claim_after_a_load(keys, owner):
        add_post(db, "bluesky:c", "A question?", author="cy")
        return claim(keys, owner)

    monkeypatch.setattr(home, "claim", claim_after_a_load)
    paper.write_summary(ITEM)
    row = db.execute("SELECT post_ids FROM item_discussions").fetchone()
    assert row["post_ids"] == ["bluesky:a", "bluesky:b", "bluesky:c"]
    assert len(calls[0]["sent"]["posts"]) == 3
