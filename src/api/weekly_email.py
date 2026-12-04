"""The weekly email: who gets it now, and sending it through Resend's HTTP API.

    python weekly_email.py                                   # one run: send to the readers due now
    python weekly_email.py --now 2026-12-07T13:30:00+00:00   # as if it were then (a dry run, a test)
    python weekly_email.py --only <user id>                  # that reader only, if due (a first test)

A Cloud Run job runs it every 15 minutes (email_job.py). Each run:
- finds the readers due: the weekly email on, on their day (users.email_day) in their time zone,
  at or past their time (email_time), with a profile whose vector is the current model's, and
  nothing sent in the last 6 days. Once their day is over they are not due: nothing is sent late;
- claims each one in the database (profiles.last_email_at) before sending, so two runs at once
  never both send. A failed send gives the claim back, so a later run tries again the same day;
- sends nothing when the newest edition is over a week old, or the reader's front page is empty;
- sends at most PER_RUN emails; the others wait for the next run;
- without RESEND_API_KEY, sends nothing and claims nothing: it logs who would get one.
It logs counts and user ids only: never an address, a token or Resend's answer, which can repeat
the address. A run that nobody is due in makes one query and renders nothing.
"""

import argparse
import logging
import os
import secrets
import sys
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

import app_routes
import httpx
import psycopg
import search
import search_client
from models import User

log = logging.getLogger("weekly_email")

RESEND_URL = os.environ.get("RESEND_URL", "https://api.resend.com")  # tests point it elsewhere
# Resend advises a subdomain, so the app's own domain keeps its reputation (the owner's steps).
SENDER = os.environ.get("EMAIL_FROM", "Rumi <weekly@mail.getrumi.me>")
APP_URL = app_routes.APP_URL  # where links point
# Resend's free plan sends 100 emails a day: a run takes half at most, so one run can't spend the
# whole day's, and it ends well inside the job's time limit (~1 s a reader).
PER_RUN = 50
SENT_WITHIN = timedelta(days=6)  # a reader sent this recently already had this week's email
STALE_AFTER = timedelta(days=7)  # an older newest edition is nothing to send

# Readers due at %(now)s. "AT TIME ZONE" turns the run's time into the reader's local time; to_char's
# day names are English whatever the database's language, as email_day stores them.
DUE_SQL = """
SELECT u.user_id, u.email, p.last_email_at,
       (%(now)s AT TIME ZONE u.timezone)::date AS local_day
FROM users u JOIN profiles p USING (user_id)
WHERE u.weekly_email
  AND p.embedding_model = %(model)s
  AND rtrim(to_char(%(now)s AT TIME ZONE u.timezone, 'day')) = u.email_day
  AND (%(now)s AT TIME ZONE u.timezone)::time >= u.email_time
  AND (p.last_email_at IS NULL OR p.last_email_at < %(now)s - %(within)s)
  AND (%(only)s::text IS NULL OR u.user_id = %(only)s)
ORDER BY u.user_id
LIMIT %(limit)s
"""
# Compare and set: the claim holds only if nobody changed last_email_at since it was read. Of two
# runs at once, the second waits for the first's update, sees the new value and claims nothing.
CLAIM_SQL = """
UPDATE profiles SET last_email_at = %(now)s
WHERE user_id = %(user)s AND last_email_at IS NOT DISTINCT FROM %(before)s
"""
RELEASE_SQL = """
UPDATE profiles SET last_email_at = %(before)s WHERE user_id = %(user)s AND last_email_at = %(now)s
"""
# The reader's unsubscribe token, made the first time: 32 random bytes.
TOKEN_SQL = """
UPDATE users SET unsubscribe_token = coalesce(unsubscribe_token, %(new)s)
WHERE user_id = %(user)s RETURNING unsubscribe_token
"""


def due(now: datetime, only: str | None = None) -> list[dict]:
    params = {"now": now, "model": search.EMBED_MODEL, "within": SENT_WITHIN, "limit": PER_RUN,
              "only": only}  # fmt: skip
    with search.connect() as conn:
        return conn.execute(DUE_SQL, params).fetchall()


def claim(reader: dict, now: datetime) -> bool:
    with search.connect() as conn:
        params = {"now": now, "user": reader["user_id"], "before": reader["last_email_at"]}
        return conn.execute(CLAIM_SQL, params).rowcount == 1


def release(reader: dict, now: datetime) -> None:
    with search.connect() as conn:
        params = {"now": now, "user": reader["user_id"], "before": reader["last_email_at"]}
        conn.execute(RELEASE_SQL, params)


def unsubscribe_query(user_id: str) -> str:
    """The "?token=…" of the reader's unsubscribe links: the page's (footer) and the one-click
    address mail clients post to (the List-Unsubscribe header), both on the frontend."""
    with search.connect() as conn:
        params = {"new": secrets.token_urlsafe(32), "user": user_id}
        token = conn.execute(TOKEN_SQL, params).fetchone()["unsubscribe_token"]
    return f"?token={quote(token)}"


def plain_text(items: list, unsubscribe: str) -> str:
    """The email's plain-text part, beside the HTML, for clients that show text only."""
    parts = ["Your week in research: your top picks on Rumi's front page today."]
    plain = app_routes.plain_math
    for item in items:
        link = APP_URL + app_routes.item_path(item.id)
        parts.append(f"{plain(item.headline)}\n{plain(item.summary)}\n{link}")
    parts.append(f"Unsubscribe: {unsubscribe}\nChange the day: {APP_URL}/account#email")
    return "\n\n".join(parts) + "\n"


def send(client: httpx.Client, key: str, reader: dict, items: list) -> str:
    """Send one reader's email: "sent", "failed" (a later run tries again) or "stop" (Resend's
    limit is reached: the run ends)."""
    query = unsubscribe_query(reader["user_id"])
    link = f"{APP_URL}/unsubscribe{query}"
    day: date = reader["local_day"]
    body = {
        "from": SENDER,
        "to": [reader["email"]],
        "subject": f"Your week in research, {day:%B} {day.day}",
        "html": app_routes.email_html(items, link),
        "text": plain_text(items, link),
        # One click (RFC 8058): the mail client posts to the link, with no page in between.
        "headers": {
            "List-Unsubscribe": f"<{APP_URL}/unsubscribe/one-click{query}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
    }
    # The same reader and day always have the same key: Resend sends a repeat once only (24 h).
    headers = {"Authorization": f"Bearer {key}",
               "Idempotency-Key": f"weekly-email/{reader['user_id']}/{day}"}  # fmt: skip
    try:
        response = client.post(f"{RESEND_URL}/emails", json=body, headers=headers)
    except httpx.HTTPError as error:
        log.warning("send failed for %s: %s", reader["user_id"], type(error).__name__)
        return "failed"
    if response.is_success:
        return "sent"
    name = error_name(response)
    # A retry whose email changed since (a new edition, a text written): the first one went out.
    if response.status_code == 409 and name == "invalid_idempotent_request":
        return "sent"
    log.warning("send failed for %s: %d %s", reader["user_id"], response.status_code, name)
    return "stop" if response.status_code == 429 else "failed"


def error_name(response: httpx.Response) -> str:
    """Resend's error name ("daily_quota_exceeded"), never its message."""
    try:
        return str(response.json().get("name", ""))
    except (ValueError, AttributeError):
        return ""


def run(now: datetime, key: str | None, client: httpx.Client | None = None,
        only: str | None = None) -> int:  # fmt: skip
    """One run at `now` (for one reader only, if given). Returns the exit code: 1 if an email due
    was not sent (the alert)."""
    readers = due(now, only)
    if not readers:
        log.info("nobody is due")
        return 0
    newest = date.fromisoformat(search_client.day())
    if now.date() - newest > STALE_AFTER:
        log.info("%d due, none sent: the newest edition is from %s", len(readers), newest)
        return 0
    if not key:
        pages = [(r, app_routes.build_digest(User(id=r["user_id"], email=r["email"])))
                 for r in readers]  # fmt: skip
        ready = [r["user_id"] for r, items in pages if items]
        log.info("dry run, no RESEND_API_KEY: %d due, %d would get one: %s", len(readers),
                 len(ready), " ".join(ready))  # fmt: skip
        return 0

    counts = dict.fromkeys(["sent", "failed", "empty", "taken"], 0)
    client = client or httpx.Client(timeout=30)
    for reader in readers:
        if not claim(reader, now):
            counts["taken"] += 1  # another run has it
            continue
        outcome = "failed"
        try:  # a bug ends the run, after giving the claim back
            items = app_routes.build_digest(User(id=reader["user_id"], email=reader["email"]))
            outcome = send(client, key, reader, items) if items else "empty"
        except (psycopg.Error, search.Unavailable, httpx.HTTPError) as error:  # this reader only
            log.warning("no email for %s: %s", reader["user_id"], type(error).__name__)
        finally:
            if outcome != "sent":
                release(reader, now)
        if outcome == "stop":
            counts["failed"] += 1
            break
        counts[outcome] += 1
        if outcome == "sent":
            log.info("sent to %s", reader["user_id"])
    log.info("%d due: %d sent, %d failed, %d with an empty page, %d taken by another run",
             len(readers), *counts.values())  # fmt: skip
    return 1 if counts["failed"] else 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Send the weekly email to the readers due now.")
    p.add_argument("--now", type=datetime.fromisoformat, help="run as if it were this time")
    p.add_argument("--only", help="this reader only (a user id), if they are due")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        p.error("--now needs a time zone, e.g. 2026-12-07T13:30:00+00:00")
    sys.exit(run(now, os.environ.get("RESEND_API_KEY"), only=args.only))


if __name__ == "__main__":
    main()
