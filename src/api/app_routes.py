"""The app's own routes (the frontend calls these).

Retrieval's /search lives in its own router file (search.py), so the two never edit the
same file.

Profiles and 👍/👎 are kept in Postgres (accounts.py), in both search modes: a restart keeps
them, and every copy of the API sees the same ones.
"""

import logging
import os
import re
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import accounts
import home
import psycopg
import search as retrieval
import search_client
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from models import Digest, Feedback, Item, Profile, User
from pylatexenc.latex2text import LatexNodes2Text
from users import get_current_user, sign_in_required

log = logging.getLogger("app")
router = APIRouter()

# How many papers each digest section shows. A fixed number for now; later the list length varies
# with the ranking's scores, between a minimum and a maximum.
DIGEST_SIZE = 5
# Where the email's "Read in Rumi" links point.
APP_URL = os.environ.get("APP_URL", "http://localhost:3000")

# Jinja fills the email template; autoescape turns "<" in a title into "&lt;" so it can't break
# the HTML.
templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(),
)

# What is math in paper text: $$...$$, \(...\) or $...$ (not \$), as in the frontend's MathText.js.
# The capture group makes split() return the math at odd positions.
MATH = re.compile(r"(\$\$[\s\S]+?\$\$|\\\([\s\S]+?\\\)|(?<!\\)\$(?:\\.|[^$\\])+?\$)")
latex = LatexNodes2Text()  # shared by every thread: converting only reads its settings


def plain_math(text: str) -> str:
    """Paper text with its math as plain characters, "$\\alpha$-divergence" as "α-divergence".

    For the email: the app renders math with KaTeX, which needs its stylesheet and fonts, and
    email clients drop both. Outside math, LaTeX's text escapes and ranges are undone, as in
    MathText.js: "72--76\\%" is "72–76%".
    """
    parts = MATH.split(text)
    for i, part in enumerate(parts):
        if i % 2:
            tex = part[2:-2] if part.startswith(("$$", "\\(")) else part[1:-1]
            # A bare % would start a LaTeX comment and hide the rest of the math.
            parts[i] = latex.latex_to_text(re.sub(r"(?<!\\)%", r"\\%", tex))
        else:
            part = re.sub(r"\\([%$&_#])", r"\1", part)
            parts[i] = re.sub(r"(?:(?<=\w)|^)--(?=\w|$)", "–", part)
    return "".join(parts)


templates.filters["plain_math"] = plain_math  # used in the template as {{ text | plain_math }}


def item_path(item_id: str) -> str:
    """An item's page in the app, "/items/arxiv:2506.05176": the id encoded, its colon kept, as the
    frontend's itemHref (lib/ids.js) writes it."""
    return "/items/" + quote(item_id, safe=":")


templates.filters["item_path"] = item_path  # {{ item.id | item_path }}

CurrentUser = Annotated[User, Depends(get_current_user)]  # FastAPI calls get_current_user


@router.get("/health")
def health(response: Response) -> dict:
    """Whether the API and its database answer (else a 503), and whether visitors must sign in.
    The frontend's footer shows "API connected"; its sign-in page offers the development user only
    when sign-in is optional."""
    try:
        with retrieval.connect() as conn:
            conn.execute("SELECT 1")
        status = "ok"
    except (retrieval.Unavailable, psycopg.Error):
        response.status_code = 503
        status = "database unavailable"
    return {"status": status, "sign_in": "required" if sign_in_required() else "optional"}


@router.get("/me")
def me(user: CurrentUser) -> User:
    """The signed-in user, or the development user when sign-in is optional and none is sent."""
    return user


@router.post("/profile")
def save_profile(profile: Profile, user: CurrentUser) -> Profile:
    """Onboarding: save what the user works on and their weekly-email choice."""
    saved = accounts.save_profile(user, profile)
    # Never log the text itself: it is the user's own description of their work.
    log.info("profile saved: %d characters, weekly email %s", len(profile.interests),
             profile.weekly_email)  # fmt: skip
    return saved


@router.get("/profile")
def get_profile(user: CurrentUser) -> Profile:
    """The user's saved profile, or 404 if they haven't done onboarding yet."""
    profile = accounts.get_profile(user.id)
    if profile is None:
        raise HTTPException(status_code=404, detail="No profile yet")
    return profile


def build_digest(user: User) -> Digest:
    """The digest's two sections: the field's headlines, then papers matched to the profile."""
    profile = accounts.get_profile(user.id)
    must_see = search_client.must_see(DIGEST_SIZE)
    shown = {item.id for item in must_see}
    # Without a profile there is nothing to match: an empty query would return arbitrary papers.
    # A paper already in "Must see" isn't repeated in "Relevant to you".
    found = search_client.search(profile.interests, DIGEST_SIZE * 2, user.id) if profile else []
    relevant = [item for item in found if item.id not in shown]
    return Digest(date=search_client.day(), must_see=must_see, relevant=relevant[:DIGEST_SIZE])


def with_votes(user: User, items: list[Item]) -> list[Item]:
    """The items with the user's 👍/👎 on each, so the buttons show it after a reload."""
    votes = accounts.get_votes(user.id, [item.id for item in items])
    return [item.model_copy(update={"vote": votes.get(item.id)}) for item in items]


@router.get("/items/{item_id}")
def item(item_id: str, user: CurrentUser) -> home.Card:
    """One paper, for its page, as the front page shows it (home.py): its headline and summary,
    the user's vote, whether they saved it, and why it's here when it is one of their picks: close
    enough to their profile (search_client.MIN_SCORE), or on a topic they follow. Ids look like
    "arxiv:2506.05176"."""
    found = search_client.get_item(item_id, user.id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such item")
    on = home.topics_on([found.id], home.followed_topics(user.id), search_client.day())
    picked = bool(found.reason_short or on.get(found.id))
    return home.cards(user, [found], on, picks=picked)[0]


@router.post("/feedback")
def feedback(vote: Feedback, user: CurrentUser) -> dict:
    """A 👍 or 👎, kept for training the ranking model. A new vote on a paper replaces the old."""
    accounts.save_vote(user, vote)
    log.info("feedback: %s on %s", vote.vote, vote.item_id)
    return {"saved": True}


@router.delete("/feedback/{item_id}", status_code=204)
def take_back_feedback(item_id: str, user: CurrentUser) -> None:
    """Take back the user's 👍/👎 on a paper (its pressed button, clicked again). Without one,
    nothing changes."""
    accounts.delete_vote(user.id, item_id)
    log.info("feedback taken back on %s", item_id)


@router.get("/email/preview", response_class=HTMLResponse)
def email_preview(user: CurrentUser) -> str:
    """The weekly email as HTML, for the in-app preview. Sending comes later."""
    week = build_digest(user)
    html = templates.get_template("weekly_email.html").render(
        sections=[("Must see this week", week.must_see), ("Relevant to you", week.relevant)],
        app_url=APP_URL,
    )
    return html
