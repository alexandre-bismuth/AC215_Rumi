"""The email, on Mondays and Fridays: who gets it now, and sending it through Resend's HTTP API.

    python weekly_email.py                                   # one run: send to the readers due now
    python weekly_email.py --now 2026-12-07T13:30:00+00:00   # as if it were then (a dry run, a test)
    python weekly_email.py --only <user id>                  # that reader only, if due (a first test)

A Cloud Run job runs it every 15 minutes (email_job.py). What a run does, and why: the README's
"Weekly email". It logs counts, user ids and error names only, never an address or a token.
"""

import argparse
import logging
import os
import secrets
import sys
import time
from datetime import UTC, date, datetime, timedelta
from urllib.parse import quote

import app_routes
import httpx
import search
import search_client
from models import User

log = logging.getLogger("weekly_email")

RESEND_URL = os.environ.get("RESEND_URL", "https://api.resend.com")  # tests point it elsewhere
# Resend advises a subdomain, so the app's own domain keeps its reputation (the owner's steps).
SENDER = os.environ.get("EMAIL_FROM", "Rumi <weekly@mail.getrumi.me>")
APP_URL = app_routes.APP_URL  # where links point
# Resend's free plan sends 100 emails a day: a run takes half at most, so one run can't spend the
# whole day's.
PER_RUN = 50
# Seconds: no new reader after this. A reader's email takes up to ~1.8 min more (a search per
# edition, up to 8 at 10 s each when cold, then Resend's 30 s), inside the job's 10 (email_job.py).
STOP_AFTER = 7 * 60
# A reader sent this recently already had this send day's email. A reader who changes time zone
# can meet the same calendar day again for up to 50 hours (Kiritimati is UTC+14, Pago Pago UTC-11);
# Monday's and Friday's emails are 3 days apart: a new time of day delays one by 2.5 hours at most.
SENT_WITHIN = timedelta(hours=50)
STALE_AFTER = timedelta(days=7)  # an older newest edition is nothing to send

# Readers due at %(now)s, never sent first, then the longest waiting. "AT TIME ZONE" turns the run's
# time into the reader's local time; a zone Postgres doesn't know counts as UTC, so one bad row
# can't stop the query. to_char's day names are English. users.email_day is no longer read.
DUE_SQL = """
WITH known AS (SELECT name FROM pg_timezone_names)
SELECT user_id, email, last_email_at, last_email_edition,
       (%(now)s AT TIME ZONE tz)::date AS local_day
FROM (SELECT u.*, p.last_email_at, p.last_email_edition, coalesce(k.name, 'UTC') AS tz
      FROM users u JOIN profiles p USING (user_id) LEFT JOIN known k ON k.name = u.timezone
      WHERE u.weekly_email AND p.embedding_model = %(model)s) r
WHERE rtrim(to_char(%(now)s AT TIME ZONE tz, 'day')) IN ('monday', 'friday')
  AND (%(now)s AT TIME ZONE tz)::time >= email_time
  AND (last_email_at IS NULL OR last_email_at < %(now)s - %(within)s)
  AND (%(only)s::text IS NULL OR user_id = %(only)s)
ORDER BY last_email_at NULLS FIRST, user_id
"""
# Compare and set: the claim holds only if nobody changed last_email_at since it was read. Of two
# runs at once, the second waits for the first's update, sees the new value and claims nothing.
# The email covers the editions after the last one's, up to the newest loaded now: an edition
# loaded later is the next email's (search_client.since).
CLAIM_SQL = """
UPDATE profiles SET last_email_at = %(now)s, last_email_edition = (SELECT max(day) FROM items)
WHERE user_id = %(user)s AND last_email_at IS NOT DISTINCT FROM %(before)s
RETURNING last_email_edition AS through
"""
RELEASE_SQL = """
UPDATE profiles SET last_email_at = %(before)s, last_email_edition = %(edition)s
WHERE user_id = %(user)s AND last_email_at = %(now)s
"""
# The reader's unsubscribe token, made the first time: 32 random bytes.
TOKEN_SQL = """
UPDATE users SET unsubscribe_token = coalesce(unsubscribe_token, %(new)s)
WHERE user_id = %(user)s RETURNING unsubscribe_token
"""


def due(now: datetime, only: str | None = None) -> list[dict]:
    params = {"now": now, "model": search.EMBED_MODEL, "within": SENT_WITHIN, "only": only}
    with search.connect() as conn:
        return conn.execute(DUE_SQL, params).fetchall()


def claim(reader: dict, now: datetime) -> dict | None:
    """The claim, with the newest edition the email covers ("through"); None if another run has
    the reader."""
    with search.connect() as conn:
        params = {"now": now, "user": reader["user_id"], "before": reader["last_email_at"]}
        return conn.execute(CLAIM_SQL, params).fetchone()


def release(reader: dict, now: datetime) -> None:
    with search.connect() as conn:
        params = {"now": now, "user": reader["user_id"], "before": reader["last_email_at"],
                  "edition": reader["last_email_edition"]}  # fmt: skip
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
    parts = ["New in your research: your best picks since your last email."]
    plain = app_routes.plain_math
    for item in items:
        link = APP_URL + app_routes.item_path(item.id)
        parts.append(f"{plain(item.headline)}\n{plain(item.summary)}\n{link}")
    parts.append(f"Unsubscribe: {unsubscribe}\nChange the time: {APP_URL}/account#email")
    return "\n\n".join(parts) + "\n"


def send(client: httpx.Client, key: str, reader: dict, items: list) -> str:
    """Send one reader's email: "sent", "failed" (a later run tries again), "refused" (Resend
    refused this email: not again that day) or "stop" (nothing more can be sent: the run ends)."""
    query = unsubscribe_query(reader["user_id"])
    link = f"{APP_URL}/unsubscribe{query}"
    day: date = reader["local_day"]
    body = {
        "from": SENDER,
        "to": [reader["email"]],
        "subject": f"New in your research, {day:%B} {day.day}",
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
    # The limit, the key, the domain or the sender: the account's, not this reader's.
    if response.status_code in (401, 403, 429) or name == "invalid_from_address":
        return "stop"
    return "refused" if 400 <= response.status_code < 500 else "failed"  # a 4xx won't change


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
        pages = [(r, app_routes.build_digest(User(id=r["user_id"], email=r["email"]),
                                             *search_client.unsent(r["user_id"])))
                 for r in readers]  # fmt: skip
        ready = [r["user_id"] for r, items in pages if items]
        log.info("dry run, no RESEND_API_KEY: %d due, %d would get one: %s", len(readers),
                 len(ready), " ".join(ready))  # fmt: skip
        return 0

    counts = dict.fromkeys(["sent", "failed", "empty", "taken"], 0)
    client = client or httpx.Client(timeout=30)
    deadline = time.monotonic() + STOP_AFTER
    for reader in readers:  # an empty page isn't an email: it doesn't count toward PER_RUN
        if counts["sent"] + counts["failed"] >= PER_RUN or time.monotonic() > deadline:
            break  # the rest wait for the next run
        claimed = claim(reader, now)
        if claimed is None:
            counts["taken"] += 1  # another run has it
            continue
        outcome = "failed"
        try:
            user = User(id=reader["user_id"], email=reader["email"])
            items = app_routes.build_digest(user, reader["last_email_edition"], claimed["through"])
            outcome = send(client, key, reader, items) if items else "empty"
        except Exception as error:  # noqa: BLE001 - this reader only: the others still get theirs
            log.warning("no email for %s: %s", reader["user_id"], type(error).__name__)
        if outcome not in ("sent", "refused"):
            release(reader, now)  # a later run tries again the same day
        if outcome == "sent":
            log.info("sent to %s", reader["user_id"])
        counts["failed" if outcome in ("stop", "refused") else outcome] += 1
        if outcome == "stop":
            break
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
    key = os.environ.get("RESEND_API_KEY")
    if key and os.environ.get("SEARCH_MODE") != "live":
        p.error("sending needs SEARCH_MODE=live: mock mode would send the example papers")
    sys.exit(run(now, key, only=args.only))


if __name__ == "__main__":
    main()
