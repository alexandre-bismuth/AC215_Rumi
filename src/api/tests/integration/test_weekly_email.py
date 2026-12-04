"""Tests for the email on Mondays and Fridays: its sending (weekly_email.py), its items
(search_client.since) and its unsubscribe link (app_routes.py).

The SQL runs on a real Postgres, skipped unless TEST_DATABASE_URL is set (test_search_sql.py's
docstring shows how to start one), in its own schema, dropped at the end. Resend is a stand-in
(httpx.MockTransport): no email is ever sent. The sending tests replace the email's items; the
items' tests search editions of 3-dimensional vectors. Addresses are made up, at example.com.
"""

import json
import logging
import os
import re
from datetime import UTC, date, datetime, timedelta

import app_routes
import home
import httpx
import psycopg
import pytest
import search
import search_client
import weekly_email
from fastapi.testclient import TestClient
from main import app
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
client = TestClient(app)
KEY = "re_test_not_a_key"
# Monday 7 December 2026, 13:30 UTC: 8:30 in New York, 14:30 in Paris, 22:30 in Tokyo.
MONDAY = datetime(2026, 12, 7, 13, 30, tzinfo=UTC)
WEDNESDAY, FRIDAY = MONDAY + timedelta(days=2), MONDAY + timedelta(days=4)
CARD = home.Card(id="arxiv:2506.05176", kind="paper", source="arxiv", url="https://arxiv.org/abs/2506.05176",
                 section="relevant", category="cs.CL", title="A title", authors=[], summary="One line.",
                 description="", abstract="", headline="A headline")  # fmt: skip


# index's tables and view, with the columns read here (3-dimensional vectors), and load_posts'.
INDEX = """
CREATE TABLE items (
    item_id text PRIMARY KEY, day date NOT NULL, kind text NOT NULL, source text NOT NULL,
    url text NOT NULL, title text NOT NULL, abstract text NOT NULL,
    published_at timestamptz NOT NULL, details jsonb NOT NULL
);
CREATE TABLE chunks (
    chunk_id text PRIMARY KEY, item_id text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord int NOT NULL, section_path text[] NOT NULL, text text NOT NULL,
    embedding vector(3) NOT NULL, vote_passage boolean NOT NULL DEFAULT true
);
CREATE VIEW passages_since AS  -- the newest 4 editions with papers keep their passages
SELECT CASE WHEN count(*) = 4 THEN min(day) END AS day
FROM (SELECT DISTINCT day FROM items WHERE kind = 'paper' ORDER BY day DESC LIMIT 4) AS newest;
"""
POSTS = """
CREATE TABLE posts (
    post_id text PRIMARY KEY, day date NOT NULL, source text NOT NULL, details jsonb NOT NULL
);
CREATE TABLE item_links (src_item text NOT NULL, dst_item text NOT NULL, relation text NOT NULL);
"""


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options="-c search_path=email_test,public")  # fmt: skip


@pytest.fixture
def schema(monkeypatch):
    """An empty test schema with the API's tables, and index's items table."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS email_test CASCADE")
        conn.execute("CREATE SCHEMA email_test")
    monkeypatch.setattr(search, "connect", connect)
    with connect() as conn:
        conn.execute(INDEX)
        with TestClient(app):  # "with" runs the API's startup, which makes the tables
            pass
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA email_test CASCADE")


@pytest.fixture
def db(schema, monkeypatch):
    """Every reader's email has one item; the newest edition is Monday's."""
    schema.execute("INSERT INTO items VALUES ('arxiv:2506.05176', '2026-12-07', 'paper', 'arxiv', "
                   "'https://arxiv.org/abs/2506.05176', 'A title', 'An abstract.', now(), '{}')")  # fmt: skip
    monkeypatch.setattr(app_routes, "build_digest", lambda user, *editions: [CARD])
    monkeypatch.setattr(search_client, "day", lambda: "2026-12-07")
    return schema


def add_reader(db, user_id: str, timezone: str, at: str = "08:30", weekly: bool = True,
               vector: bool = True) -> None:  # fmt: skip
    db.execute("INSERT INTO users (user_id, email, weekly_email, email_time, timezone) "
               "VALUES (%s, %s, %s, %s, %s)",
               (user_id, f"{user_id}@example.com", weekly, at, timezone))  # fmt: skip
    embedding = str([0.1] * 1024) if vector else None
    db.execute("INSERT INTO profiles (user_id, interests, embedding, embedding_model) "
               "VALUES (%s, 'retrieval', %s, %s)",
               (user_id, embedding, search.EMBED_MODEL if vector else None))  # fmt: skip


def three_zones(db) -> None:
    for user_id, zone in [("ny", "America/New_York"), ("paris", "Europe/Paris"),
                          ("tokyo", "Asia/Tokyo")]:  # fmt: skip
        add_reader(db, user_id, zone)


class Resend:
    """A stand-in for Resend's API: answers each request with the next status, or raises the next
    error (200 when none are left), and keeps the requests."""

    def __init__(self, *answers: tuple[int, dict]):
        self.answers, self.requests = list(answers), []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.answers.pop(0) if self.answers else (200, {"id": "email-id"})
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer[0], json=answer[1])

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))

    def recipients(self) -> list[str]:
        return [json.loads(r.content)["to"][0].split("@")[0] for r in self.requests]


def run(at: datetime, resend: Resend, key: str | None = KEY) -> int:
    return weekly_email.run(at, key, resend.client())


@pytest.mark.parametrize(("at", "expected"), [
    (MONDAY, ["ny", "paris", "tokyo"]),                       # Monday morning everywhere
    (MONDAY - timedelta(minutes=15), ["paris", "tokyo"]),     # 8:15 in New York: not yet
    (datetime(2026, 12, 6, 23, 30, tzinfo=UTC), ["tokyo"]),   # Monday 8:30 in Tokyo, Sunday in New York
    (datetime(2026, 12, 8, 4, 0, tzinfo=UTC), ["ny"]),        # Tuesday in Paris and Tokyo: too late
    (FRIDAY, ["ny", "paris", "tokyo"]),                       # Friday morning everywhere
    (WEDNESDAY, []),                                          # never on Wednesday
])  # fmt: skip
def test_readers_in_three_zones_get_it_on_monday_and_friday_from_8_30_their_time(db, at, expected):
    three_zones(db)
    resend = Resend()
    assert run(at, resend) == 0
    assert resend.recipients() == expected


def test_a_new_time_or_time_zone_never_sends_twice_on_one_day(db):
    add_reader(db, "ny", "America/New_York")
    resend = Resend()
    run(MONDAY, resend)
    db.execute("UPDATE users SET email_time = '18:00'")
    run(MONDAY + timedelta(hours=10), resend)  # 18:30 in New York, the same Monday: none
    db.execute("UPDATE users SET timezone = 'Pacific/Honolulu', email_time = '08:30'")
    run(MONDAY + timedelta(hours=5), resend)  # Monday 8:30 in Honolulu, 5 h later: none
    run(FRIDAY + timedelta(hours=5), resend)  # Friday 8:30 in Honolulu
    assert len(resend.requests) == 2  # Monday's, and Friday's


def test_a_time_zone_postgres_does_not_know_counts_as_utc(db):
    three_zones(db)
    add_reader(db, "bad", "Not/A_Zone")
    resend = Resend()
    run(MONDAY, resend)
    assert sorted(resend.recipients()) == ["bad", "ny", "paris", "tokyo"]


def test_a_new_time_zone_across_the_date_line_never_sends_twice_on_one_day(db):
    """Mailed at Monday 0:00 in Kiritimati (UTC+14), the reader moves to Pago Pago (UTC-11): its
    Monday ends 49 hours later. Nothing more that Monday, whatever the run."""
    add_reader(db, "kiri", "Pacific/Kiritimati", at="00:00")
    resend = Resend()
    sent = datetime(2026, 12, 6, 10, 0, tzinfo=UTC)  # Monday 0:00 in Kiritimati
    run(sent, resend)
    db.execute("UPDATE users SET timezone = 'Pacific/Pago_Pago'")
    for minutes in range(15, 49 * 60 + 15, 15):  # to Tuesday 0:00 in Pago Pago
        run(sent + timedelta(minutes=minutes), resend)
    assert len(resend.requests) == 1


def test_monday_still_goes_after_friday_across_spring_forward_and_a_new_time(db, monkeypatch):
    """Friday 12 March 2027 at 23:30 in New York, then the reader moves to 0:00: Monday 0:00 is
    47.5 hours later (the clocks spring forward on Sunday). Monday's goes once 50 hours have
    passed, at 2:45, still on Monday."""
    monkeypatch.setattr(search_client, "day", lambda: "2027-03-12")
    add_reader(db, "ny", "America/New_York", at="23:30")
    resend = Resend()
    run(datetime(2027, 3, 13, 4, 30, tzinfo=UTC), resend)  # Friday 23:30 EST
    db.execute("UPDATE users SET email_time = '00:00'")
    monday = datetime(2027, 3, 15, 4, 0, tzinfo=UTC)  # Monday 0:00 EDT
    for minutes in range(0, 24 * 60, 15):
        run(monday + timedelta(minutes=minutes), resend)
    assert len(resend.requests) == 2
    sent = db.execute("SELECT last_email_at FROM profiles").fetchone()["last_email_at"]
    assert sent == monday + timedelta(hours=2, minutes=45)


def test_never_twice_on_a_send_day(db):
    three_zones(db)
    resend = Resend()
    for day in (MONDAY, WEDNESDAY, FRIDAY):
        for minutes in range(0, 600, 15):  # every run of the day
            run(day + timedelta(minutes=minutes), resend)
    assert sorted(resend.recipients()) == ["ny", "ny", "paris", "paris", "tokyo", "tokyo"]


def test_of_two_runs_at_once_only_one_claims_a_reader(db):
    add_reader(db, "ny", "America/New_York")
    first, second = weekly_email.due(FRIDAY), weekly_email.due(FRIDAY + timedelta(seconds=1))
    assert weekly_email.claim(first[0], FRIDAY) == {"through": date(2026, 12, 7)}
    assert weekly_email.claim(second[0], FRIDAY + timedelta(seconds=1)) is None


def test_a_failed_send_is_tried_again_the_same_day_then_dropped(db):
    three_zones(db)
    resend = Resend((500, {"name": "application_error"}))
    assert run(MONDAY, resend) == 1  # ny failed: the alert
    assert resend.recipients() == ["ny", "paris", "tokyo"]
    run(MONDAY + timedelta(minutes=15), resend)
    assert resend.recipients()[3:] == ["ny"]  # tried again, and sent

    add_reader(db, "late", "America/New_York")
    down = Resend(*[(503, {})] * 100)
    for minutes in range(15, 915, 15):  # Resend down until midnight in New York
        run(MONDAY + timedelta(minutes=minutes), down)
    assert len(down.requests) == 60  # tried at every run of the day
    assert run(MONDAY + timedelta(hours=16), Resend()) == 0  # Tuesday 0:30: not sent late
    row = db.execute("SELECT last_email_at, last_email_edition FROM profiles "
                     "WHERE user_id = 'late'").fetchone()  # fmt: skip
    assert row == {"last_email_at": None, "last_email_edition": None}  # the claim given back


def test_the_same_day_has_the_same_idempotency_key(db):
    add_reader(db, "ny", "America/New_York")
    resend = Resend((500, {}))
    run(MONDAY, resend)
    run(MONDAY + timedelta(minutes=15), resend)
    keys = {r.headers["Idempotency-Key"] for r in resend.requests}
    assert keys == {"weekly-email/ny/2026-12-07"}


def test_a_changed_retry_that_resend_already_sent_counts_as_sent(db):
    add_reader(db, "ny", "America/New_York")
    resend = Resend((409, {"name": "invalid_idempotent_request"}))
    assert run(MONDAY, resend) == 0
    run(MONDAY + timedelta(minutes=15), resend)
    assert len(resend.requests) == 1


@pytest.mark.parametrize(("status", "name"), [
    (429, "daily_quota_exceeded"), (403, "invalid_api_key"), (422, "invalid_from_address"),
])  # fmt: skip
def test_an_account_error_ends_the_run_and_the_rest_wait(db, status, name):
    three_zones(db)
    resend = Resend((status, {"name": name}))
    assert run(MONDAY, resend) == 1
    assert resend.recipients() == ["ny"]
    run(MONDAY + timedelta(minutes=15), resend)
    assert resend.recipients()[1:] == ["ny", "paris", "tokyo"]


def test_a_refused_email_is_not_tried_again_that_day(db):
    three_zones(db)
    resend = Resend((422, {"name": "validation_error"}))
    assert run(MONDAY, resend) == 1  # the alert
    run(MONDAY + timedelta(minutes=15), resend)
    assert resend.recipients() == ["ny", "paris", "tokyo"]  # ny once


def test_warnings_name_the_error_never_the_address_or_resends_message(db, caplog):
    three_zones(db)
    resend = Resend((500, {"name": "application_error", "message": "ny@example.com is wrong"}),
                    httpx.ReadTimeout("no answer for paris@example.com"))  # fmt: skip
    run(MONDAY, resend)
    assert "send failed for ny: 500 application_error" in caplog.text
    assert "send failed for paris: ReadTimeout" in caplog.text
    assert "@" not in caplog.text and "wrong" not in caplog.text


def test_a_run_sends_at_most_per_run_emails_never_sent_first_then_longest_waiting(db, monkeypatch):
    for user_id in "abcd":
        add_reader(db, user_id, "America/New_York")
    for user_id, days in [("a", 8), ("b", 14)]:  # c and d never had one
        db.execute("UPDATE profiles SET last_email_at = %s WHERE user_id = %s",
                   (MONDAY - timedelta(days=days), user_id))  # fmt: skip
    monkeypatch.setattr(app_routes, "build_digest",
                        lambda user, *editions: [] if user.id == "d" else [CARD])  # fmt: skip
    monkeypatch.setattr(weekly_email, "PER_RUN", 2)
    resend = Resend()
    run(MONDAY, resend)
    assert resend.recipients() == ["c", "b"]  # d's empty page isn't an email: no count
    run(MONDAY + timedelta(minutes=15), resend)
    assert resend.recipients() == ["c", "b", "a"]
    monkeypatch.setattr(weekly_email, "STOP_AFTER", -1)  # past the run's time: nobody claimed
    run(MONDAY + timedelta(days=7), resend)
    assert len(resend.requests) == 3


def test_nothing_is_sent_without_a_recent_edition_or_with_an_empty_page(db, monkeypatch):
    three_zones(db)
    resend = Resend()
    monkeypatch.setattr(search_client, "day", lambda: "2026-11-29")  # 8 days before
    run(MONDAY, resend)
    monkeypatch.setattr(search_client, "day", lambda: "2026-12-07")
    monkeypatch.setattr(app_routes, "build_digest", lambda user, *editions: [])
    run(MONDAY, resend)
    assert resend.requests == []
    monkeypatch.setattr(app_routes, "build_digest", lambda user, *editions: [CARD])
    run(MONDAY + timedelta(minutes=15), resend)  # a page that fills later that day is sent
    assert len(resend.requests) == 3


def test_no_email_without_the_choice_a_profile_or_its_vector(db):
    add_reader(db, "off", "America/New_York", weekly=False)
    add_reader(db, "novector", "America/New_York", vector=False)
    db.execute("INSERT INTO users (user_id, email, weekly_email) "
               "VALUES ('noprofile', 'noprofile@example.com', true)")  # fmt: skip
    resend = Resend()
    run(MONDAY, resend)
    assert resend.requests == []


def test_without_a_key_it_is_a_dry_run_that_logs_ids_only(db, caplog):
    three_zones(db)
    caplog.set_level(logging.INFO)
    assert run(MONDAY, Resend(), key=None) == 0
    assert "3 would get one: ny paris tokyo" in caplog.text
    assert "@" not in caplog.text
    claimed = db.execute("SELECT count(*) FROM profiles WHERE last_email_at IS NOT NULL")
    assert claimed.fetchone()["count"] == 0


def test_the_email_has_both_parts_and_one_click_unsubscribe_and_logs_no_address(db, caplog):
    add_reader(db, "ny", "America/New_York")
    caplog.set_level(logging.INFO)
    resend = Resend()
    run(MONDAY, resend)
    request = resend.requests[0]
    assert request.url == "https://api.resend.com/emails"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    token = db.execute("SELECT unsubscribe_token FROM users").fetchone()["unsubscribe_token"]
    assert len(token) == 43  # 32 random bytes
    assert body["from"] == "Rumi <weekly@mail.getrumi.me>" and body["to"] == ["ny@example.com"]
    assert body["subject"] == "New in your research, December 7"
    assert f"http://localhost:3000/unsubscribe?token={token}" in body["html"]
    assert "A headline\nOne line.\nhttp://localhost:3000/items/arxiv:2506.05176" in body["text"]
    assert body["headers"] == {
        "List-Unsubscribe": f"<http://localhost:3000/unsubscribe/one-click?token={token}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }
    assert "@" not in caplog.text and token not in caplog.text
    run(MONDAY + timedelta(days=7), resend)  # the next week's link is the same
    assert token in json.loads(resend.requests[1].content)["html"]


def test_a_failing_page_skips_its_reader_only(db, monkeypatch):
    three_zones(db)

    def page(user, *editions):
        if user.id == "paris":
            raise RuntimeError("a bug")
        return [CARD]

    monkeypatch.setattr(app_routes, "build_digest", page)
    resend = Resend()
    assert run(MONDAY, resend) == 1
    assert resend.recipients() == ["ny", "tokyo"]
    monkeypatch.setattr(app_routes, "build_digest", lambda user, *editions: [CARD])
    run(MONDAY + timedelta(minutes=15), resend)  # the claim was given back
    assert resend.recipients() == ["ny", "tokyo", "paris"]


def test_the_email_escapes_its_texts():
    card = CARD.model_copy(update={"headline": "<script>x</script>"})
    html = app_routes.email_html([card])
    assert "&lt;script&gt;" in html and "<script>" not in html


def test_the_unsubscribe_link_turns_off_its_readers_email_only(db, monkeypatch, caplog):
    monkeypatch.delenv("SIGN_IN")  # as on Cloud Run: sign-in required, yet none needed here
    add_reader(db, "ny", "America/New_York")
    add_reader(db, "paris", "Europe/Paris")
    run(MONDAY, Resend())
    caplog.set_level(logging.INFO)
    token = db.execute("SELECT unsubscribe_token FROM users WHERE user_id = 'ny'").fetchone()
    for sent in ["not-a-token", token["unsubscribe_token"], token["unsubscribe_token"]]:
        assert client.post("/email/unsubscribe", json={"token": sent}).status_code == 204
    rows = db.execute("SELECT user_id, weekly_email FROM users ORDER BY user_id").fetchall()
    assert rows == [{"user_id": "ny", "weekly_email": False},
                    {"user_id": "paris", "weekly_email": True}]  # fmt: skip
    assert "an unsubscribe link was used" in caplog.text
    assert token["unsubscribe_token"] not in caplog.text and "not-a-token" not in caplog.text


def test_main_reads_the_time_and_the_key_and_sends_in_live_mode_only(db, monkeypatch, caplog):
    add_reader(db, "ny", "America/New_York")
    monkeypatch.delenv("RESEND_API_KEY", raising=False)
    caplog.set_level(logging.INFO)
    with pytest.raises(SystemExit) as stop:
        weekly_email.main(["--now", MONDAY.isoformat()])
    assert stop.value.code == 0 and "1 would get one: ny" in caplog.text
    with pytest.raises(SystemExit):
        weekly_email.main(["--now", "2026-12-07T13:30"])  # no time zone
    monkeypatch.setenv("RESEND_API_KEY", KEY)
    monkeypatch.setenv("SEARCH_MODE", "mock")
    with pytest.raises(SystemExit) as stop:  # the example papers: refused, nothing claimed
        weekly_email.main(["--now", MONDAY.isoformat()])
    assert stop.value.code == 2
    assert db.execute("SELECT last_email_at FROM profiles").fetchone()["last_email_at"] is None


def test_only_sends_to_that_reader(db):
    three_zones(db)
    resend = Resend()
    weekly_email.run(MONDAY, KEY, resend.client(), only="paris")
    assert resend.recipients() == ["paris"]


# The editions, each loaded when a test says: its items' ids and the vector of each one's passage,
# [1, y, 0]. Every reader's profile is [1, 0, 0]: the smaller y, the closer. Papers on weekdays,
# a lab's announcement on Saturday 12/12.
EDITIONS = {
    "2026-12-01": [("arxiv:1201", 0.2)],
    "2026-12-02": [("arxiv:1202", 0.25)],
    "2026-12-03": [("arxiv:1203", 0.3)],
    "2026-12-04": [("arxiv:1204", 0.1), ("arxiv:1204-far", 3)],  # far: under the cutoff
    "2026-12-07": [("arxiv:1207", 0)],
    "2026-12-08": [("arxiv:1208", 0.5)],
    "2026-12-09": [("arxiv:1209", 0.2)],
    "2026-12-10": [("arxiv:1210", 0.3)],
    "2026-12-11": [("arxiv:1211", 0.15)],
    "2026-12-12": [("lab:1212", 0.35)],
    "2026-12-14": [("arxiv:1214", 0.05)],
}
EVENING = timedelta(hours=9, minutes=30)  # from MONDAY: 18:00 in New York


@pytest.fixture
def week(schema, monkeypatch):
    """Live mode, no edition loaded yet."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    monkeypatch.setattr(search_client, "_profile_vector", lambda user_id, text: [1.0, 0.0, 0.0])
    return schema


def load(db, *days: str) -> None:
    """index's load of these editions: each item, with its one passage."""
    for day in days:
        for item_id, y in EDITIONS[day]:
            kind = "paper" if item_id.startswith("arxiv:") else "announcement"
            db.execute("INSERT INTO items VALUES (%s, %s, %s, %s, %s, %s, 'An abstract.', %s, '{}')",
                       (item_id, day, kind, item_id.split(":")[0], f"https://example.org/{item_id}",
                        f"Title of {item_id}", day))  # fmt: skip
            db.execute("INSERT INTO chunks VALUES (%s, %s, 0, '{Abstract}', 'Text.', %s)",
                       (f"{item_id}#c0", item_id, str([1, y, 0])))  # fmt: skip


def emails(resend: Resend) -> list[tuple[str, list[str]]]:
    """Each email sent: its reader, and its items' ids in order."""
    bodies = [json.loads(r.content) for r in resend.requests]
    return [(b["to"][0].split("@")[0], re.findall(r"/items/(\S+)", b["text"])) for b in bodies]


def test_each_edition_is_in_one_email_ranked_by_relevance_whatever_its_day(week):
    """A reader at 8:30 in New York, before the daily load (about 9:30), and one at 18:00, after
    it. The newest 4 editions with papers keep their passages (index --prune): enough for each."""
    add_reader(week, "ny", "America/New_York")
    add_reader(week, "late", "America/New_York", at="18:00")
    resend = Resend()
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    run(MONDAY, resend)
    load(week, "2026-12-07")  # Monday's edition, at 9:40
    run(MONDAY + EVENING, resend)
    load(week, "2026-12-08", "2026-12-09")
    run(WEDNESDAY, resend)
    run(WEDNESDAY + EVENING, resend)
    load(week, "2026-12-10")
    run(FRIDAY, resend)
    load(week, "2026-12-11")
    run(FRIDAY + EVENING, resend)
    load(week, "2026-12-12")  # Saturday's announcement
    run(MONDAY + timedelta(days=7), resend)
    load(week, "2026-12-14")
    run(MONDAY + timedelta(days=7) + EVENING, resend)
    assert emails(resend) == [
        ("ny", ["arxiv:1204", "arxiv:1201", "arxiv:1202", "arxiv:1203"]),  # a first email
        ("late", ["arxiv:1207", "arxiv:1204", "arxiv:1202", "arxiv:1203"]),  # 12/01: no passages
        # Monday's edition, loaded after ny's Monday email, is in Friday's, first: by relevance.
        ("ny", ["arxiv:1207", "arxiv:1209", "arxiv:1210", "arxiv:1208"]),
        ("late", ["arxiv:1211", "arxiv:1209", "arxiv:1210", "arxiv:1208"]),
        ("ny", ["arxiv:1211", "lab:1212"]),
        ("late", ["arxiv:1214", "lab:1212"]),
    ]


def prune(db) -> None:
    """index --prune: items older than the newest 4 editions with papers keep their abstract only."""
    db.execute("DELETE FROM chunks WHERE NOT vote_passage AND item_id IN "
               "(SELECT item_id FROM items WHERE day < (SELECT day FROM passages_since))")  # fmt: skip


def test_an_edition_pruned_between_two_emails_is_ranked_on_its_abstracts(week):
    """A reader at 9:30 in New York, while the edition loads (9:25 to 9:45): Monday's email goes
    before Monday's load, Friday's after Friday's. Five editions with papers come between, and
    Monday's has kept only its abstracts: it is in Friday's email, ranked on them (third), not on
    the closer passage it had (first)."""
    add_reader(week, "mid", "America/New_York", at="09:30")
    resend = Resend()
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    run(MONDAY + timedelta(hours=1), resend)
    load(week, "2026-12-07")
    week.execute("UPDATE chunks SET embedding = '[1, 0.25, 0]' WHERE chunk_id = 'arxiv:1207#c0'")
    week.execute("INSERT INTO chunks VALUES ('arxiv:1207#c1', 'arxiv:1207', 1, '{Results}', "
                 "'Text.', '[1, 0, 0]', false)")  # fmt: skip
    load(week, "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11")
    prune(week)
    run(FRIDAY + timedelta(hours=1), resend)
    assert [ids for _, ids in emails(resend)] == [
        ["arxiv:1204", "arxiv:1201", "arxiv:1202", "arxiv:1203"],
        ["arxiv:1211", "arxiv:1209", "arxiv:1207", "arxiv:1210", "arxiv:1208"],
    ]


def test_a_friday_send_failed_before_the_load_and_retried_after_it_loses_nothing(week):
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    run(MONDAY, Resend())
    load(week, "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10")
    assert run(FRIDAY, Resend((500, {"name": "application_error"}))) == 1
    load(week, "2026-12-11")
    prune(week)  # Monday's edition keeps its abstracts only
    resend = Resend()
    run(FRIDAY + timedelta(hours=1, minutes=15), resend)  # 9:45, after Friday's load
    assert emails(resend) == [
        ("ny", ["arxiv:1207", "arxiv:1211", "arxiv:1209", "arxiv:1210", "arxiv:1208"])
    ]


def test_an_email_after_weeks_covers_8_days_at_most(week):
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    load(week, "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11")
    week.execute("UPDATE profiles SET last_email_edition = '2026-11-13'")
    resend = Resend()
    run(FRIDAY, resend)  # the 8 days before Friday 12/11: from Friday 12/04, not 12/01 to 12/03
    assert emails(resend) == [
        ("ny", ["arxiv:1207", "arxiv:1204", "arxiv:1211", "arxiv:1209", "arxiv:1210"])
    ]


def test_an_edition_loaded_after_the_claim_is_the_next_emails(week, monkeypatch):
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    week.execute("UPDATE profiles SET last_email_edition = '2026-12-03'")
    claim = weekly_email.claim

    def claim_then_load(reader, now):
        claimed = claim(reader, now)
        load(week, "2026-12-07")  # Monday's edition commits between the claim and the search
        return claimed

    monkeypatch.setattr(weekly_email, "claim", claim_then_load)
    resend = Resend()
    run(MONDAY, resend)
    monkeypatch.setattr(weekly_email, "claim", claim)
    run(FRIDAY, resend)
    assert emails(resend) == [("ny", ["arxiv:1204"]), ("ny", ["arxiv:1207"])]


def test_attention_counts_as_much_for_an_older_edition(week):
    """Tuesday's paper, with a post liked 5 times (hot 2.8: x1.14), comes before Monday's closer
    one: its hot is not divided by its age, as the front page's is (x1.05 on Thursday's page)."""
    week.execute(POSTS)
    week.execute("""INSERT INTO posts VALUES ('hn:1', '2026-12-08', 'hn', '{"points": 5}')""")
    week.execute("INSERT INTO item_links VALUES ('hn:1', 'arxiv:1208', 'discusses')")
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10")
    resend = Resend()
    run(FRIDAY, resend)
    assert emails(resend) == [("ny", ["arxiv:1208", "arxiv:1207", "arxiv:1209", "arxiv:1210"])]


def test_nothing_new_since_the_last_email_sends_nothing_until_an_edition_loads(week):
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04")
    week.execute("UPDATE profiles SET last_email_edition = '2026-12-04'")  # Friday's email had it
    resend = Resend()
    run(MONDAY, resend)
    assert resend.requests == []
    row = week.execute("SELECT last_email_at, last_email_edition FROM profiles").fetchone()
    assert row == {"last_email_at": None, "last_email_edition": date(2026, 12, 4)}  # given back
    load(week, "2026-12-07")
    run(MONDAY + timedelta(hours=1, minutes=15), resend)  # 9:45: Monday's edition is new
    assert emails(resend) == [("ny", ["arxiv:1207"])]


def test_the_preview_shows_the_emails_items(week):
    add_reader(week, "dev-user", "America/New_York")  # the preview's reader, without sign-in
    load(week, "2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-07")
    week.execute("UPDATE profiles SET last_email_edition = '2026-12-02'")
    preview = client.get("/email/preview").text
    resend = Resend()
    run(MONDAY, resend)
    assert emails(resend) == [("dev-user", ["arxiv:1207", "arxiv:1204", "arxiv:1203"])]
    assert re.findall(r'/items/([^"]+)"', preview) == ["arxiv:1207", "arxiv:1204", "arxiv:1203"]
    assert "Nothing new since your last email yet." in client.get("/email/preview").text  # sent


def test_what_the_reader_saved_or_voted_on_is_left_out_whenever(week):
    """A 👎 on Thursday's paper and a save of Tuesday's, on Thursday's front page (after its
    edition ended): neither is in Friday's email."""
    add_reader(week, "ny", "America/New_York")
    load(week, "2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10")
    week.execute("INSERT INTO feedback (user_id, item_id, vote, voted_at) "
                 "VALUES ('ny', 'arxiv:1210', 'down', '2026-12-10 20:00Z')")  # fmt: skip
    week.execute("INSERT INTO saved VALUES ('ny', 'arxiv:1208', '2026-12-10 20:00Z')")
    resend = Resend()
    run(FRIDAY, resend)
    assert emails(resend) == [("ny", ["arxiv:1207", "arxiv:1209"])]
