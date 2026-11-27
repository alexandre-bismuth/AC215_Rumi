"""Data shapes the API sends to the frontend.

These describe what the screens show (digest cards, the detail page), not the
pipeline's records. In live mode, search_client.py fills Item from the items table and
the search's results.
"""

from typing import Literal
from zoneinfo import available_timezones

from pydantic import BaseModel, ConfigDict, Field, field_validator

# The IANA time-zone names, e.g. "America/New_York". Read once: the call scans the tz database.
TIMEZONES = available_timezones()


class Figure(BaseModel):
    """One figure from a paper, shown on the detail page.

    Either may be missing: some pipeline figures have only a local file (no url yet) or no
    caption. The page shows only figures with a url.
    """

    url: str | None = None
    caption: str | None = None


class Item(BaseModel):
    """One paper as the app shows it (a digest card or a detail page)."""

    id: str  # source-prefixed, e.g. "arxiv:2506.05176"
    section: Literal["must_see", "relevant"]  # which digest section it belongs to
    category: str  # arXiv category, e.g. "cs.CL"
    title: str
    authors: list[str]
    summary: str  # 1–2 lines on the digest card
    description: str  # "About this work" on the detail page
    abstract: str  # verbatim arXiv abstract, collapsed on the detail page
    submitted_date: str | None = None  # ISO date, e.g. "2025-06-05"
    figures: list[Figure] = []  # 0 to 3 figures
    # Why the paper was picked: one line on the card, a paragraph on the detail page.
    # Only "relevant" items have them.
    reason_short: str | None = None
    reason_long: str | None = None
    vote: Literal["up", "down"] | None = None  # the user's 👍/👎 on it, if they gave one


class User(BaseModel):
    """The signed-in user (users.py): their Firebase uid and email, or the development user."""

    id: str
    email: str
    provider: str | None = None  # how they signed in: "google.com", "github.com"; None for dev-user


class Profile(BaseModel):
    """What the user told us at onboarding. Stored only as this text and these choices."""

    model_config = ConfigDict(str_strip_whitespace=True)  # "   " is empty, so refused

    # "What are you working on?", in their own words; it becomes a search query in live mode
    interests: str = Field(min_length=1, max_length=2000)
    weekly_email: bool = True  # opt-in, checked by default
    # read from the browser, e.g. "America/New_York"; for the email
    timezone: str = "UTC"

    @field_validator("timezone")
    @classmethod
    def known_timezone(cls, name: str) -> str:
        """Refuse a name the tz database doesn't know (422): the profiles table can't check it."""
        if name not in TIMEZONES:
            raise ValueError("unknown time zone; use an IANA name, e.g. America/New_York")
        return name


class Digest(BaseModel):
    """Today's papers, in the digest's two sections. No paper is in both."""

    date: str  # ISO date of the papers
    must_see: list[Item]
    relevant: list[Item]


class Feedback(BaseModel):
    """A 👍 or 👎 on one paper."""

    # "<source>:<id>", as the pipeline writes them (rumi_common.schemas.Item), e.g. "arxiv:2610.13672"
    item_id: str = Field(max_length=100, pattern=r"^[a-z]+:\S+$")
    vote: Literal["up", "down"]
