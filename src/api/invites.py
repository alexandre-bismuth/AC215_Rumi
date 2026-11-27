"""Gemini features are invite-only (the public beta): requests, approvals, and each user's credit.

- A user asks once (POST /gemini/request); an admin approves or declines on the site's /admin page.
  Admins are Firebase uids listed in ADMIN_UIDS (comma-separated), never emails: emails aren't
  unique (ADR 0055) and GitHub's aren't verified. Unset: no admins.
- An approved user gets GEMINI_CREDIT dollars ($10) of Gemini, paid by us, across every use: the
  chat, the suggestions and the summary of their sources. Before each call llm.py holds the call's
  most against the user's credit (`reserve`), under a per-user lock, so parallel calls can't all
  pass on the same credit; once the call ends the row gets its real cost (`settle`), or goes if
  Gemini billed nothing (`cancel`).
- Locally (SIGN_IN=optional: make app, CI, the tests) every user counts as approved, with the same
  credit, so the app works with no setup. GEMINI_INVITES=required turns that off, to try the
  invite flow on a laptop.
- Deleting an account (DELETE /me) keeps only what an admin decided and what was spent, under a
  one-way hash of the uid: signing in again with the same account brings that back, rather than
  a fresh request and a second credit. No email, no text.
Spend rows hold token counts and dollars, never text.
"""

import hashlib
import logging
import os
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

import psycopg
import search
from fastapi import APIRouter, Depends, HTTPException
from models import User
from pydantic import BaseModel
from users import get_current_user, sign_in_required

log = logging.getLogger("invites")
router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]
# none: never asked; requested: waiting for an admin; on: approved, with credit left; used_up:
# approved, credit spent; declined: an admin said no.
State = Literal["none", "requested", "on", "used_up", "declined"]

SCHEMA = """
-- One row per user who asked for Gemini. No foreign key to users: as the chat's tables, a user
-- can ask before they have a users row. delete_user() removes it.
CREATE TABLE IF NOT EXISTS gemini_access (
    user_id      text PRIMARY KEY,               -- the Firebase uid
    email        text NOT NULL,                  -- shown to the admin; GitHub's isn't verified
    provider     text,                           -- "google.com", "github.com"
    status       text NOT NULL DEFAULT 'requested'
                 CHECK (status IN ('requested', 'approved', 'declined')),
    credit       numeric(12, 6),                 -- dollars granted on approval
    requested_at timestamptz NOT NULL DEFAULT now(),
    decided_at   timestamptz,
    decided_by   text                            -- the admin's uid
);

-- One row per Gemini call, charged to the user whose request made it: counts and dollars only.
-- While the call runs, the row holds its most (zero counts, estimated); then its real cost.
CREATE TABLE IF NOT EXISTS gemini_spend (
    spend_id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         text NOT NULL,
    kind            text NOT NULL,               -- llm.py's use: "suggest" or "chat"
    model           text NOT NULL,
    input_tokens    int NOT NULL,                -- cached ones included, charged in full
    output_tokens   int NOT NULL,                -- thinking excluded
    thinking_tokens int NOT NULL,
    estimated       boolean NOT NULL DEFAULT false,  -- guessed from characters (a stopped stream)
    dollars         numeric(12, 6) NOT NULL,
    spent_at        timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gemini_spend_user ON gemini_spend (user_id);

-- A deleted account's decision and spend, under a SHA-256 of its uid: Firebase uids are random,
-- so the hash can't be turned back into one. No email, no dates, no text.
CREATE TABLE IF NOT EXISTS gemini_deleted (
    uid_hash text PRIMARY KEY,
    status   text NOT NULL CHECK (status IN ('approved', 'declined')),
    credit   numeric(12, 6),
    spent    numeric(12, 6) NOT NULL
);
"""

ACCESS = """
SELECT a.status, a.credit,
       (SELECT coalesce(sum(dollars), 0) FROM gemini_spend WHERE user_id = %(user)s) AS spent
FROM (SELECT %(user)s AS user_id) u LEFT JOIN gemini_access a USING (user_id)
"""

# Everyone who asked (or one user), waiting ones first, with what each has spent.
REQUESTS = """
SELECT a.user_id, a.email, a.provider, a.status, a.credit, a.requested_at,
       coalesce(sum(s.dollars), 0) AS spent
FROM gemini_access a LEFT JOIN gemini_spend s USING (user_id)
WHERE %(user)s::text IS NULL OR a.user_id = %(user)s
GROUP BY a.user_id
ORDER BY a.status <> 'requested', a.requested_at DESC
"""


class Access(BaseModel):
    """What a user may do with Gemini, as the pages show it."""

    state: State
    credit: float | None = None  # dollars granted, once approved
    left: float | None = None  # dollars left, once approved
    available: bool = True  # False where this copy has no Gemini key (a fresh clone, CI)
    admin: bool = False
    pending: int | None = None  # requests waiting, for admins only


class Request(BaseModel):
    """A request, as the admin page lists it."""

    user_id: str
    email: str
    provider: str | None
    status: Literal["requested", "approved", "declined"]
    credit: float | None
    spent: float
    requested_at: datetime


class Decision(BaseModel):
    decision: Literal["approve", "decline"]


def create_tables() -> None:
    """Create the tables if they don't exist (main.py, at startup)."""
    with search.connect() as conn:
        conn.execute(SCHEMA)


def uid_hash(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()


def delete_user(conn: psycopg.Connection, user_id: str) -> None:
    """Remove the user's request and spend, keeping only a decision and what was spent
    (gemini_deleted). DELETE /me calls it in its transaction. A call still running counts at what
    it holds."""
    conn.execute(
        "INSERT INTO gemini_deleted (uid_hash, status, credit, spent) "
        "SELECT %(hash)s, a.status, a.credit, "
        "(SELECT coalesce(sum(dollars), 0) FROM gemini_spend WHERE user_id = %(user)s) "
        "FROM gemini_access a WHERE a.user_id = %(user)s AND a.status <> 'requested' "
        "ON CONFLICT (uid_hash) DO UPDATE SET status = excluded.status, "
        "credit = excluded.credit, spent = excluded.spent",
        {"hash": uid_hash(user_id), "user": user_id},
    )
    conn.execute("DELETE FROM gemini_access WHERE user_id = %s", (user_id,))
    conn.execute("DELETE FROM gemini_spend WHERE user_id = %s", (user_id,))


def credit() -> Decimal:
    """The dollars an approved user gets (GEMINI_CREDIT, $10 by default)."""
    return Decimal(os.environ.get("GEMINI_CREDIT") or "10")


def admins() -> set[str]:
    """The admins' Firebase uids (ADMIN_UIDS)."""
    return {uid.strip() for uid in os.environ.get("ADMIN_UIDS", "").split(",") if uid.strip()}


def everyone_approved() -> bool:
    """Locally (sign-in optional) every user counts as approved, unless GEMINI_INVITES=required."""
    return not sign_in_required() and os.environ.get("GEMINI_INVITES") != "required"


def access(user_id: str, conn: psycopg.Connection | None = None) -> Access:
    """The user's state and credit left, on `conn` if given."""
    if conn is None:
        with search.connect() as own:
            return access(user_id, own)
    row = conn.execute(ACCESS, {"user": user_id}).fetchone()
    status, granted = row["status"], row["credit"]
    if everyone_approved():
        status, granted = "approved", credit()
    if status != "approved":
        return Access(state=status or "none")
    left = max(granted - row["spent"], Decimal(0))
    return Access(state="on" if left > 0 else "used_up", credit=granted, left=left)


def reserve(user_id: str, kind: str, model: str, most: float) -> tuple[State, int | None]:
    """Before a call: the user's state and, if "on", a spend row holding `most` dollars (the call's
    most) against their credit. One user's reservations wait for each other: each sees what the
    ones before it hold, so a user with little left gets one call, not one per parallel request.
    A call that ends past its credit is the only overshoot."""
    with search.connect() as conn, conn.transaction():  # the lock ends with the transaction
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('gemini:' || %s))", (user_id,))
        state = access(user_id, conn).state
        if state != "on":
            return state, None
        row = conn.execute(
            "INSERT INTO gemini_spend (user_id, kind, model, input_tokens, output_tokens, "
            "thinking_tokens, estimated, dollars) VALUES (%s, %s, %s, 0, 0, 0, true, %s) "
            "RETURNING spend_id",
            (user_id, kind, model, most),
        ).fetchone()
    return state, row["spend_id"]


def settle(spend_id: int, counts: dict, dollars: float, estimated: bool) -> None:
    """After a call: its real counts and cost replace what `reserve` held."""
    with search.connect() as conn:
        conn.execute(
            "UPDATE gemini_spend SET input_tokens = %s, output_tokens = %s, thinking_tokens = %s, "
            "estimated = %s, dollars = %s WHERE spend_id = %s",
            (counts["input"], counts["output"], counts["thinking"], estimated, dollars, spend_id),
        )


def cancel(spend_id: int) -> None:
    """A call that failed before Gemini answered (Vertex bills none): what it held goes."""
    with search.connect() as conn:
        conn.execute("DELETE FROM gemini_spend WHERE spend_id = %s", (spend_id,))


def require_admin(user: User) -> None:
    if user.id not in admins():
        raise HTTPException(status_code=403, detail="Admins only")


# --- Routes ---


@router.get("/gemini")
def get_access(user: CurrentUser) -> Access:
    """The user's Gemini state, and whether this copy can call Gemini at all; for an admin, also
    how many requests are waiting."""
    import llm  # here, not at the top: llm.py imports this module

    result = access(user.id)
    result.available = llm.available("suggest")
    if user.id in admins():
        with search.connect() as conn:
            result.pending = conn.execute(
                "SELECT count(*) AS n FROM gemini_access WHERE status = 'requested'"
            ).fetchone()["n"]
        result.admin = True
    return result


@router.post("/gemini/request")
def request_access(user: CurrentUser) -> Access:
    """Ask for Gemini. Asking again changes nothing, whatever the answer was. An account deleted
    and signed into again gets back its earlier answer and what it had spent."""
    if access(user.id).state == "none":
        with search.connect() as conn, conn.transaction():
            earlier = conn.execute(
                "DELETE FROM gemini_deleted WHERE uid_hash = %s RETURNING status, credit, spent",
                (uid_hash(user.id),),
            ).fetchone()
            conn.execute(
                "INSERT INTO gemini_access (user_id, email, provider, status, credit, decided_at) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (user_id) DO NOTHING",
                (user.id, user.email.lower(), user.provider,
                 earlier["status"] if earlier else "requested",
                 earlier["credit"] if earlier else None,
                 datetime.now().astimezone() if earlier else None),
            )  # fmt: skip
            if earlier and earlier["spent"] > 0:
                conn.execute(
                    "INSERT INTO gemini_spend (user_id, kind, model, input_tokens, output_tokens, "
                    "thinking_tokens, estimated, dollars) "
                    "VALUES (%s, 'earlier', 'before deletion', 0, 0, 0, false, %s)",
                    (user.id, earlier["spent"]),
                )
        if not earlier:
            log.info("Gemini access requested")  # no id; a log-based alert emails the team
    return get_access(user)


@router.get("/admin/gemini")
def list_requests(user: CurrentUser) -> list[Request]:
    """Every request, waiting ones first. Admins only."""
    require_admin(user)
    with search.connect() as conn:
        return [Request(**row) for row in conn.execute(REQUESTS, {"user": None}).fetchall()]


@router.post("/admin/gemini/{user_id}")
def decide(user_id: str, decision: Decision, admin: CurrentUser) -> Request:
    """Approve (with GEMINI_CREDIT dollars) or decline a waiting request. Admins only. A declined
    request can still be approved (a decline by mistake); an approved one changes no more, so a
    second click can't grant the credit again."""
    require_admin(admin)
    approve = decision.decision == "approve"
    can_change = ("requested", "declined") if approve else ("requested",)
    with search.connect() as conn:
        changed = conn.execute(
            "UPDATE gemini_access SET status = %s, credit = %s, decided_at = now(), "
            "decided_by = %s WHERE user_id = %s AND status = ANY(%s) RETURNING user_id",
            ("approved" if approve else "declined", credit() if approve else None, admin.id,
             user_id, list(can_change)),
        ).fetchone()  # fmt: skip
        if changed is None:
            raise HTTPException(status_code=409, detail="No request this user can be given")
        row = conn.execute(REQUESTS, {"user": user_id}).fetchone()
    log.info("Gemini access %s", "approved" if approve else "declined")
    return Request(**row)
