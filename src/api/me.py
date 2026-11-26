"""The signed-in user's account: their preferences, and deleting everything Rumi keeps about them.

Preferences (the weekly email and the time zone) are columns on users, so a user has them from
their first sign-in, before any profile. The account page (/account) reads and changes them.
"""

import logging
from datetime import time
from typing import Annotated, Literal

import accounts
import chat
import home
import onboarding
import search
import search_client
from fastapi import APIRouter, Depends
from models import TIMEZONES, User
from pydantic import BaseModel, field_serializer, field_validator
from users import get_current_user

log = logging.getLogger("me")
router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]
Day = Literal["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# The columns, added to the users table accounts.py creates. It already exists wherever the API
# has run, so CREATE TABLE IF NOT EXISTS can't add them: they are added once, when the first one
# is missing. Users from before keep the weekly-email choice and time zone of their profile.
COLUMNS = """
DO $$ BEGIN
IF NOT EXISTS (SELECT FROM information_schema.columns WHERE table_schema = current_schema()
               AND table_name = 'users' AND column_name = 'weekly_email') THEN
    ALTER TABLE users
        ADD COLUMN weekly_email boolean NOT NULL DEFAULT false,  -- opt-in: off until chosen
        ADD COLUMN email_day text NOT NULL DEFAULT 'monday' CHECK (email_day IN
            ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')),
        -- On the hour or the half hour, in the user's time zone.
        ADD COLUMN email_time time NOT NULL DEFAULT '08:30'
            CHECK (date_trunc('minute', email_time) = email_time
                   AND extract(minute FROM email_time) IN (0, 30)),
        ADD COLUMN timezone text NOT NULL DEFAULT 'UTC';  -- IANA name, checked by the API
    UPDATE users SET weekly_email = p.weekly_email, timezone = p.timezone
    FROM profiles p WHERE p.user_id = users.user_id;
END IF;
END $$;
"""

GET = "SELECT weekly_email, email_day, email_time, timezone FROM users WHERE user_id = %s"

# A change sends only some fields: the others are NULL here, and coalesce keeps their value.
SAVE = """
UPDATE users SET weekly_email = coalesce(%(weekly_email)s, weekly_email),
                 email_day = coalesce(%(email_day)s, email_day),
                 email_time = coalesce(%(email_time)s, email_time),
                 timezone = coalesce(%(timezone)s, timezone)
WHERE user_id = %(user_id)s
RETURNING weekly_email, email_day, email_time, timezone
"""


class Preferences(BaseModel):
    """The weekly email (whether, which day, what time) and the user's time zone. The defaults
    are a new user's, as in the columns above."""

    weekly_email: bool = False
    email_day: Day = "monday"
    email_time: time = time(8, 30)  # sent and shown as "08:30"
    timezone: str = "UTC"  # e.g. "America/New_York"

    @field_validator("email_time")
    @classmethod
    def whole_or_half_hour(cls, value: time) -> time:
        if value.minute not in (0, 30) or value.second or value.microsecond or value.tzinfo:
            raise ValueError("on the hour or the half hour, e.g. 08:30")
        return value

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, name: str) -> str:
        if name not in TIMEZONES:
            raise ValueError("unknown time zone; use an IANA name, e.g. America/New_York")
        return name

    @field_serializer("email_time")
    def hours_and_minutes(self, value: time) -> str:
        return value.strftime("%H:%M")


# Everything Rumi keeps about a user, one function per area, each deleting its own rows on the
# connection it is given. DELETE /me runs them in this order, in one transaction. The users row
# goes last: other tables point to it. A test fails if a module has a delete_user not listed here.
DELETERS = [home.delete_user, onboarding.delete_user, chat.delete_user, accounts.delete_user]


def create_columns() -> None:
    """Add the preference columns to users, once (main.py, at startup)."""
    with search.connect() as conn:
        conn.execute(COLUMNS)


@router.get("/me/preferences")
def get_preferences(user: CurrentUser) -> Preferences:
    """The user's preferences; the defaults until they save one (they have no users row yet)."""
    with search.connect() as conn:
        row = conn.execute(GET, (user.id,)).fetchone()
    return Preferences(**row) if row else Preferences()


@router.patch("/me/preferences")
def save_preferences(change: Preferences, user: CurrentUser) -> Preferences:
    """Change some preferences (the fields sent); returns all of them, as saved."""
    sent = change.model_dump(exclude_unset=True, mode="python")
    with search.connect() as conn, conn.transaction():  # a failed save leaves no new user row
        accounts._add_user(conn, user)  # the user's first write makes their row
        row = conn.execute(SAVE, {**dict.fromkeys(Preferences.model_fields), **sent,
                                  "user_id": user.id}).fetchone()  # fmt: skip
    log.info("preferences saved: %s", ", ".join(sent))  # which fields, never the values
    return Preferences(**row)


@router.delete("/me", status_code=204)
def delete_me(user: CurrentUser) -> None:
    """Delete everything Rumi keeps about the user, at once: all of it or, if one part fails,
    none of it. Signing out, and deleting the sign-in itself (Firebase), is the frontend's job."""
    with search.connect() as conn, conn.transaction():
        for delete_user in DELETERS:
            delete_user(conn, user.id)
    search_client._reasons.pop(user.id, None)  # the passages of their last search, in memory
    log.info("a user deleted their data")  # no id: the logs keep nothing about them
