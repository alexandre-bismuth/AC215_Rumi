"""The front page's days, hot score and order (ranking.py, search_client.front) on a real Postgres
with pgvector.

Skipped unless TEST_DATABASE_URL is set (test_search_sql.py's docstring shows how to start a
database). Everything is created in its own schema, dropped at the end.

The week: papers on Tuesday 11/17, Friday 11/20 and Monday 11/23, an announcement on Saturday
11/21, nothing on Sunday, and one paper of 11/10, before the window.
"""

import os
from datetime import date

import psycopg
import pytest
import ranking
import search
import search_client
from fastapi.testclient import TestClient
from main import app
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")

FRIDAY, SATURDAY, MONDAY = date(2026, 11, 20), date(2026, 11, 21), date(2026, 11, 23)


def as_on(conn, day: date) -> None:
    """The database as it was on that morning: later items and posts are gone."""
    conn.execute("DELETE FROM items WHERE day > %s", (day,))
    if conn.execute("SELECT to_regclass('posts') AS t").fetchone()["t"]:
        conn.execute("DELETE FROM posts WHERE day > %s", (day,))


# index's and load_posts' tables, with the columns these read (3-dimensional vectors).
SCHEMA = """
CREATE TABLE items (
    item_id text PRIMARY KEY, day date NOT NULL, kind text NOT NULL, source text NOT NULL,
    url text NOT NULL, title text NOT NULL, abstract text NOT NULL,
    published_at timestamptz NOT NULL, details jsonb NOT NULL, categories text[] NOT NULL,
    run_id text NOT NULL
);
CREATE TABLE chunks (
    chunk_id text PRIMARY KEY, item_id text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord int NOT NULL, section_path text[] NOT NULL, text text NOT NULL,
    embedding vector(3) NOT NULL
);
"""
POSTS = """
CREATE TABLE posts (
    post_id text PRIMARY KEY, day date NOT NULL, source text NOT NULL, details jsonb NOT NULL
);
CREATE TABLE item_links (
    src_item text NOT NULL REFERENCES posts ON DELETE CASCADE, dst_item text NOT NULL,
    relation text NOT NULL, PRIMARY KEY (src_item, dst_item, relation)
);
"""
# id, day, kind, vector of its one chunk (the profile is [1, 0, 0]).
ITEMS = [
    ("arxiv:old", "2026-11-10", "paper", [1, 0, 0]),
    ("arxiv:tue", "2026-11-17", "paper", [1, 0.1, 0]),
    ("arxiv:fri", "2026-11-20", "paper", [1, 0.2, 0]),
    ("arxiv:fri-quiet", "2026-11-20", "paper", [1, 0, 0]),
    ("arxiv:fri-small", "2026-11-20", "paper", [1, 0.05, 0]),
    ("arxiv:liked", "2026-11-20", "paper", [0, 1, 0]),
    ("arxiv:reposted", "2026-11-20", "paper", [0, 1, 0]),
    ("lab:sat", "2026-11-21", "announcement", [1, 0.3, 0]),
    ("arxiv:mon", "2026-11-23", "paper", [1, 0.4, 0]),
]
# id, day, source, likes, replies, the items it links.
POST_ROWS = [
    ("hn:1", "2026-11-21", "hn", 50, 20, ["arxiv:fri"]),
    ("bluesky:a", "2026-11-20", "bluesky", 4, 1, ["arxiv:fri"]),  # ENGAGED: 5 likes and replies
    ("bluesky:b", "2026-11-20", "bluesky", 3, 1, ["arxiv:tue"]),  # one short of it
    ("bluesky:feed1", "2026-11-20", "bluesky", 0, 0, ["arxiv:fri-quiet", "arxiv:tue"]),
    ("bluesky:feed2", "2026-11-21", "bluesky", 0, 0, ["arxiv:fri-quiet"]),
    ("hn:old", "2026-11-11", "hn", 400, 300, ["arxiv:old"]),
    ("hn:late", "2026-11-24", "hn", 90, 40, ["arxiv:mon"]),  # after Monday: unseen as on Monday
    ("bluesky:c", "2026-11-21", "bluesky", 3, 0, ["arxiv:fri-small"]),  # a comment liked 3 times
    ("bluesky:liked", "2026-11-20", "bluesky", 30, 0, ["arxiv:liked"]),  # one post liked 30 times
    *[(f"bluesky:repost{n}", "2026-11-20", "bluesky", 1, 0, ["arxiv:reposted"]) for n in range(10)],
]


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options="-c search_path=ranking_test,public")  # fmt: skip


def add_posts(conn) -> None:
    conn.execute(POSTS)
    for post_id, day, source, likes, replies, links in POST_ROWS:
        details = Jsonb({"points": likes, "comments": replies})
        conn.execute("INSERT INTO posts VALUES (%s, %s, %s, %s)", (post_id, day, source, details))
        for item_id in links:
            conn.execute("INSERT INTO item_links VALUES (%s, %s, 'discusses')", (post_id, item_id))
    # The same post linking the same paper twice, as two relations: its likes count once.
    conn.execute("INSERT INTO item_links VALUES ('hn:1', 'arxiv:fri', 'links_to')")


@pytest.fixture
def db(monkeypatch):
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS ranking_test CASCADE")
        conn.execute("CREATE SCHEMA ranking_test")
    monkeypatch.setattr(search, "connect", connect)
    monkeypatch.setattr(search, "embed_profile", lambda text: [1.0, 0.0, 0.0])
    monkeypatch.setenv("SEARCH_MODE", "live")
    with connect() as conn:
        conn.execute(SCHEMA)
        for item_id, day, kind, vector in ITEMS:
            source = item_id.split(":")[0]
            conn.execute("INSERT INTO items VALUES (%s, %s, %s, %s, %s, %s, 'An abstract.', %s, "
                         "'{}', '{}', 'index-1')",
                         (item_id, day, kind, source, f"https://example.org/{item_id}",
                          f"Title of {item_id}", day))  # fmt: skip
            conn.execute("INSERT INTO chunks VALUES (%s, %s, 0, '{Abstract}', 'Text.', %s)",
                         (f"{item_id}#c0000", item_id, str(vector)))  # fmt: skip
        with TestClient(app):  # the API's startup creates saved, feedback and users
            pass
        conn.execute("INSERT INTO users (user_id, email) VALUES ('ada', 'a@x'), ('bo', 'b@x')")
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA ranking_test CASCADE")


def test_today_is_the_newest_edition_with_papers(db):
    days = ranking.days(db)
    assert (days.today, days.newest) == (MONDAY, MONDAY)
    assert days.window == [MONDAY, SATURDAY, FRIDAY]  # Friday to Monday: not Tuesday 11/17
    assert search_client.day() == "2026-11-23"
    as_on(db, SATURDAY)  # Saturday's edition holds an announcement only
    days = ranking.days(db)
    assert (days.today, days.newest) == (FRIDAY, SATURDAY)
    assert days.window == [SATURDAY, FRIDAY]  # 11/18 to 11/21, the days with items


def test_the_newest_edition_counts_a_day_of_posts_only(db):
    """Saturday morning: comments loaded, no item yet. Friday's papers are then a day old."""
    as_on(db, SATURDAY)
    db.execute("DELETE FROM items WHERE item_id = 'lab:sat'")
    assert ranking.days(db).newest == FRIDAY
    add_posts(db)
    as_on(db, SATURDAY)
    assert ranking.days(db).newest == SATURDAY  # hn:1 and bluesky:feed2


def test_after_a_long_break_in_papers_the_window_still_ends_at_the_newest_edition(db):
    """Five days of announcements only after Friday: Friday's papers are out of the window (and of
    the database's passages), so the page has the announcements alone."""
    for day in ("2026-11-24", "2026-11-25"):
        db.execute("INSERT INTO items SELECT 'lab:' || %s, %s, 'announcement', source, url, "
                   "title, abstract, published_at, details, categories, run_id FROM items "
                   "WHERE item_id = 'lab:sat'", (day, day))  # fmt: skip
        db.execute("INSERT INTO chunks SELECT 'lab:' || %s || '#c0000', 'lab:' || %s, ord, "
                   "section_path, text, embedding FROM chunks WHERE item_id = 'lab:sat'",
                   (day, day))  # fmt: skip
    db.execute("DELETE FROM items WHERE day = %s", (MONDAY,))
    days = ranking.days(db)
    assert (days.today, days.newest) == (FRIDAY, date(2026, 11, 25))
    assert FRIDAY not in days.window
    _, found = search_client.front("speech")
    assert {item.id for item, _, _ in found} == {"lab:2026-11-24", "lab:2026-11-25"}


def test_without_papers_today_is_the_newest_edition(db):
    db.execute("DELETE FROM items WHERE kind = 'paper'")
    assert ranking.days(db).today == SATURDAY


def test_search_and_context_search_use_today(db):
    """A day of announcements only, newer than the last papers, is not today."""
    db.execute("DELETE FROM items WHERE day = %s", (MONDAY,))
    db.execute("INSERT INTO items SELECT 'lab:sun', '2026-11-22', kind, source, url, title, "
               "abstract, published_at, details, categories, run_id FROM items "
               "WHERE item_id = 'lab:sat'")  # fmt: skip
    assert db.execute(f"SELECT {ranking.TODAY} AS day").fetchone()["day"] == FRIDAY
    found = {r.item_id for r in search.search("speech", vector=[1.0, 0.0, 0.0])}
    assert found == {i for i, day, _, _ in ITEMS if day == "2026-11-20"}  # Friday's


def test_likes_count_not_posts_and_sources_need_engagement(db):
    add_posts(db)
    counted = ranking.signals(db, ["arxiv:fri", "arxiv:fri-quiet", "arxiv:tue", "arxiv:mon"])
    fri = counted["arxiv:fri"]
    assert (fri.likes, fri.replies, fri.sources) == (54, 21, 2)  # hn:1 once, despite two links
    tue = counted["arxiv:tue"]
    assert (tue.likes, tue.replies, tue.sources) == (3, 1, 0)  # under ENGAGED: no site
    quiet = counted["arxiv:fri-quiet"]
    assert (quiet.likes, quiet.replies, quiet.sources) == (0, 0, 0)  # two unliked feed posts
    assert ranking.hot(quiet, 0) == 0.0
    assert counted["arxiv:mon"].likes == 90


def test_one_post_liked_30_times_beats_ten_liked_once(db):
    """The hand check through the database: likes are counted, not posts."""
    add_posts(db)
    counted = ranking.signals(db, ["arxiv:liked", "arxiv:reposted"])
    assert (counted["arxiv:liked"].likes, counted["arxiv:reposted"].likes) == (30, 10)
    assert ranking.hot(counted["arxiv:liked"], 0) > ranking.hot(counted["arxiv:reposted"], 0)


def test_readers_count_once_each_and_only_from_three(db):
    """Ada saved and liked Monday's paper, Bo saved it: two readers, so it counts nothing, and
    neither can see from the page what the other did. Cy's 👍 makes three. 👎 never counts."""
    db.execute("INSERT INTO users (user_id, email) VALUES ('cy', 'c@x'), ('di', 'd@x')")
    db.execute("INSERT INTO saved (user_id, item_id) VALUES ('ada', 'arxiv:mon'), "
               "('bo', 'arxiv:mon')")  # fmt: skip
    db.execute("INSERT INTO feedback (user_id, item_id, vote) VALUES ('ada', 'arxiv:mon', 'up'), "
               "('bo', 'arxiv:tue', 'down'), ('cy', 'arxiv:tue', 'down'), "
               "('di', 'arxiv:tue', 'down')")  # fmt: skip
    assert ranking.signals(db, ["arxiv:mon", "arxiv:tue"]) == {}  # no posts tables: no error
    db.execute("INSERT INTO feedback (user_id, item_id, vote) VALUES ('cy', 'arxiv:mon', 'up')")
    counted = ranking.signals(db, ["arxiv:mon", "arxiv:tue"])
    assert counted == {"arxiv:mon": ranking.Signals(readers=3)}


def test_one_readers_save_moves_nothing_on_anothers_page(db, monkeypatch):
    """Ada saving Saturday's announcement neither brings it to Bo's Monday page nor gives it hot."""
    monkeypatch.setattr(search_client, "_profile_vector", lambda user_id, text: [1.0, 0.0, 0.0])
    monkeypatch.setattr(search_client.accounts, "with_votes", lambda user_id, vector: None)
    db.execute("INSERT INTO saved (user_id, item_id) VALUES ('ada', 'lab:sat')")
    _, found = search_client.front("speech", user_id="bo")
    assert "lab:sat" not in {item.id for item, _, _ in found}
    assert ranking.window_hot(db)[1] == {}


def test_an_announcements_type_adds_its_prior_when_one_is_set(db, monkeypatch):
    db.execute("""UPDATE items SET details = '{"type": "release"}' WHERE item_id = 'lab:sat'""")
    assert ranking.window_hot(db)[1] == {}  # no prior set: the type counts nothing
    monkeypatch.setattr(ranking, "TYPE_PRIOR", {"release": 1.0})
    assert ranking.window_hot(db)[1] == {"lab:sat": (SATURDAY, 1.0 / 3)}  # two days old


def test_an_announcements_type_adds_its_prior_when_one_is_set(db, monkeypatch):
    home_texts = "INSERT INTO item_texts (item_id, headline, summary, model, type, takeaways) "
    db.execute(home_texts + "VALUES ('lab:sat', 'H', 'S.', 'm', 'release', '{a,b,c}')")
    assert ranking.window_hot(db, SATURDAY)[1] == {}  # no prior set: the type counts nothing
    monkeypatch.setattr(ranking, "TYPE_PRIOR", {"release": 1.0})
    assert ranking.window_hot(db, SATURDAY)[1] == {"lab:sat": (SATURDAY, 1.0)}


def test_without_the_posts_tables_hot_is_zero(db):
    assert ranking.window_hot(db)[1] == {}
    assert search_client.hot_top(5) == []


def test_hot_decays_from_the_items_edition(db):
    add_posts(db)
    as_on(db, MONDAY)
    day, hot = ranking.window_hot(db)[1]["arxiv:fri"]
    raw = ranking.Signals(likes=54, replies=21, sources=2).raw()
    assert (day, hot) == (FRIDAY, pytest.approx(raw / 4))  # three days old: (1 + 3) ** 1


def test_the_top_by_hot_covers_the_window_only(db):
    add_posts(db)
    assert search_client.hot_top(5)[0][0].id == "arxiv:mon"  # with 11/24's story
    as_on(db, MONDAY)
    # arxiv:old and arxiv:tue are outside the window; unliked feed posts give arxiv:fri-quiet none.
    top = [item.id for item, _ in search_client.hot_top(5)]
    assert top[0] == "arxiv:fri" and "arxiv:tue" not in top and "arxiv:fri-quiet" not in top


def test_mondays_page_keeps_fridays_hot_paper_and_drops_the_quiet_one(db):
    add_posts(db)
    as_on(db, MONDAY)
    window, found = search_client.front("speech")
    ids = [item.id for item, _, _ in found]
    assert window.today == MONDAY
    # The hand check through the database: Friday's 50-point Hacker News thread stays on Monday,
    # Friday's Bluesky comment liked 3 times does not; quiet Friday and Saturday are left out.
    assert ids == ["arxiv:fri", "arxiv:mon"]
    assert [item.day for item, _, _ in found] == ["2026-11-20", "2026-11-23"]
    # On Saturday, Friday is today: all its papers are there, and Saturday's announcement.
    as_on(db, SATURDAY)
    window, found = search_client.front("speech")
    assert window.today == FRIDAY
    assert {item.id for item, _, _ in found} == {
        "arxiv:fri", "arxiv:fri-quiet", "arxiv:fri-small", "lab:sat"}  # fmt: skip


def test_what_the_reader_saved_or_voted_on_before_todays_edition_is_left_out(db):
    """Monday's edition ends at 8:00 am Eastern (13:00 UTC in November): what Ada did before was
    on an earlier front page; what she did after is on Monday's, and stays."""
    db.execute("INSERT INTO saved (user_id, item_id, saved_at) VALUES "
               "('ada', 'arxiv:fri', '2026-11-20 15:00Z'), ('ada', 'arxiv:tue', '2026-11-23 12:59Z'), "
               "('ada', 'arxiv:mon', '2026-11-23 13:01Z')")  # fmt: skip
    db.execute("INSERT INTO feedback (user_id, item_id, vote, voted_at) VALUES "
               "('ada', 'lab:sat', 'down', '2026-11-21 12:00Z')")  # fmt: skip
    ids = ["arxiv:fri", "arxiv:mon", "lab:sat", "arxiv:tue"]
    assert search_client._dealt_with("ada", ids, MONDAY) == {"arxiv:fri", "lab:sat", "arxiv:tue"}
    assert search_client._dealt_with("bo", ids, MONDAY) == set()
    assert search_client._dealt_with("ada", ids, None) == set()  # an empty database
