"""Tests for the weekly email's sending (weekly_email.py) and unsubscribe link (app_routes.py).

The SQL runs on a real Postgres, skipped unless TEST_DATABASE_URL is set (test_search_sql.py's
docstring shows how to start one), in its own schema, dropped at the end. Resend is a stand-in
(httpx.MockTransport) and the front page is replaced: no email is ever sent. Addresses are made
up, at example.com.
"""

import json
import logging
import os
from datetime import UTC, datetime, timedelta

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
CARD = home.Card(id="arxiv:2506.05176", kind="paper", source="arxiv", url="https://arxiv.org/abs/2506.05176",
                 section="relevant", category="cs.CL", title="A title", authors=[], summary="One line.",
                 description="", abstract="", headline="A headline")  # fmt: skip


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options="-c search_path=email_test,public")  # fmt: skip


@pytest.fixture
def db(monkeypatch):
    """An empty test schema with the API's tables; every reader's page has one item, today."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS email_test CASCADE")
        conn.execute("CREATE SCHEMA email_test")
    monkeypatch.setattr(search, "connect", connect)
    with TestClient(app):  # "with" runs the API's startup, which makes the tables
        pass
    monkeypatch.setattr(app_routes, "build_digest", lambda user: [CARD])
    monkeypatch.setattr(search_client, "day", lambda: "2026-12-07")
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA email_test CASCADE")


def add_reader(db, user_id: str, timezone: str, day: str = "monday", at: str = "08:30",
               weekly: bool = True, vector: bool = True) -> None:  # fmt: skip
    db.execute("INSERT INTO users (user_id, email, weekly_email, email_day, email_time, timezone) "
               "VALUES (%s, %s, %s, %s, %s, %s)",
               (user_id, f"{user_id}@example.com", weekly, day, at, timezone))  # fmt: skip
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
])  # fmt: skip
def test_readers_in_three_zones_get_it_on_monday_from_8_30_their_time(db, at, expected):
    three_zones(db)
    resend = Resend()
    assert run(at, resend) == 0
    assert resend.recipients() == expected


def test_a_new_day_and_time_take_effect_the_next_week_never_twice_in_one(db, monkeypatch):
    add_reader(db, "ny", "America/New_York")
    resend = Resend()
    run(MONDAY, resend)
    db.execute("UPDATE users SET email_day = 'sunday', email_time = '18:00'")
    sunday = datetime(2026, 12, 13, 23, 0, tzinfo=UTC)  # 18:00 in New York, 6 days 9 h later
    for at in [sunday - timedelta(minutes=30), sunday, sunday + timedelta(days=1)]:
        run(at, resend)  # 17:30, then 18:00 the same week, then Monday: none
    monkeypatch.setattr(search_client, "day", lambda: "2026-12-20")
    run(sunday + timedelta(days=7), resend)
    assert len(resend.requests) == 2  # Monday's, and the next Sunday's


def test_a_time_zone_postgres_does_not_know_counts_as_utc(db):
    three_zones(db)
    add_reader(db, "bad", "Not/A_Zone")
    resend = Resend()
    run(MONDAY, resend)
    assert sorted(resend.recipients()) == ["bad", "ny", "paris", "tokyo"]


def test_never_twice_in_a_week(db):
    three_zones(db)
    resend = Resend()
    for minutes in range(0, 600, 15):  # every run of the day
        run(MONDAY + timedelta(minutes=minutes), resend)
    assert sorted(resend.recipients()) == ["ny", "paris", "tokyo"]
    run(MONDAY + timedelta(days=7), resend)  # next Monday: again
    assert len(resend.requests) == 6


def test_of_two_runs_at_once_only_one_claims_a_reader(db):
    add_reader(db, "ny", "America/New_York")
    first, second = weekly_email.due(MONDAY), weekly_email.due(MONDAY + timedelta(seconds=1))
    assert weekly_email.claim(first[0], MONDAY)
    assert not weekly_email.claim(second[0], MONDAY + timedelta(seconds=1))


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
    assert db.execute("SELECT last_email_at FROM profiles WHERE user_id = 'late'").fetchone() == {
        "last_email_at": None
    }  # fmt: skip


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


def test_a_refused_email_is_not_tried_again_that_week(db):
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
    monkeypatch.setattr(app_routes, "build_digest", lambda user: [] if user.id == "d" else [CARD])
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
    monkeypatch.setattr(app_routes, "build_digest", lambda user: [])
    run(MONDAY, resend)
    assert resend.requests == []
    monkeypatch.setattr(app_routes, "build_digest", lambda user: [CARD])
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
    assert body["subject"] == "Your week in research, December 7"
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

    def page(user):
        if user.id == "paris":
            raise RuntimeError("a bug")
        return [CARD]

    monkeypatch.setattr(app_routes, "build_digest", page)
    resend = Resend()
    assert run(MONDAY, resend) == 1
    assert resend.recipients() == ["ny", "tokyo"]
    monkeypatch.setattr(app_routes, "build_digest", lambda user: [CARD])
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
