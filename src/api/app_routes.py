"""The app's own routes (the frontend calls these).

Retrieval's /search lives in its own router file (search.py), so the two never edit the
same file.

MS2 keeps profiles and feedback in memory: they are lost when the API restarts. A database
table replaces these two dicts once accounts are real (MS3).
"""

import logging
import os
from datetime import date
from pathlib import Path
from typing import Annotated

import search_client
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, select_autoescape
from models import Digest, Feedback, Item, Profile, User
from users import get_current_user

log = logging.getLogger("app")
router = APIRouter()

# How many papers each digest section shows. MS2: a fixed number; later the list length varies
# with the ranking's scores, between a minimum and a maximum.
DIGEST_SIZE = 5
# Where the email's "Read in Rumi" links point.
APP_URL = os.environ.get("APP_URL", "http://localhost:3000")

profiles: dict[str, Profile] = {}  # user id -> their profile
feedback_log: list[dict] = []  # every 👍/👎, in order

# Jinja fills the email template; autoescape turns "<" in a title into "&lt;" so it can't break
# the HTML.
templates = Environment(
    loader=FileSystemLoader(Path(__file__).parent / "templates"),
    autoescape=select_autoescape(),
)

CurrentUser = Annotated[User, Depends(get_current_user)]  # FastAPI calls get_current_user


@router.get("/health")
def health() -> dict:
    """Liveness check. The frontend's footer calls this to show "API connected"."""
    return {"status": "ok"}


@router.get("/me")
def me(user: CurrentUser) -> User:
    """The signed-in user (the development user in MS2)."""
    return user


@router.post("/profile")
def save_profile(profile: Profile, user: CurrentUser) -> Profile:
    """Onboarding: save what the user works on and their weekly-email choice."""
    profiles[user.id] = profile
    # Never log the text itself: it is the user's own description of their work.
    log.info("profile saved: %d characters, weekly email %s", len(profile.interests),
             profile.weekly_email)  # fmt: skip
    return profile


@router.get("/profile")
def get_profile(user: CurrentUser) -> Profile:
    """The user's saved profile, or 404 if they haven't done onboarding yet."""
    if user.id not in profiles:
        raise HTTPException(status_code=404, detail="No profile yet")
    return profiles[user.id]


def build_digest(user: User) -> Digest:
    """The digest's two sections: the field's headlines, then papers matched to the profile."""
    profile = profiles.get(user.id)
    must_see = search_client.must_see(DIGEST_SIZE)
    shown = {item.id for item in must_see}
    # Without a profile there is nothing to match: an empty query would return arbitrary papers.
    # A paper already in "Must see" isn't repeated in "Relevant to you".
    found = search_client.search(profile.interests, DIGEST_SIZE * 2) if profile else []
    relevant = [item for item in found if item.id not in shown]
    return Digest(date=date.today().isoformat(), must_see=must_see, relevant=relevant[:DIGEST_SIZE])


@router.get("/digest")
def digest(user: CurrentUser) -> Digest:
    """Today's digest for the signed-in user."""
    return build_digest(user)


@router.get("/items/{item_id}")
def item(item_id: str) -> Item:
    """One paper, for its detail page. Ids look like "arxiv:2506.05176"."""
    found = search_client.get_item(item_id)
    if found is None:
        raise HTTPException(status_code=404, detail="No such paper")
    return found


@router.post("/feedback")
def feedback(vote: Feedback, user: CurrentUser) -> dict:
    """A 👍 or 👎. Kept for training the ranking model later (the user, the paper, the vote)."""
    feedback_log.append({"user_id": user.id, "item_id": vote.item_id, "vote": vote.vote})
    log.info("feedback: %s on %s", vote.vote, vote.item_id)
    return {"saved": True}


@router.get("/email/preview", response_class=HTMLResponse)
def email_preview(user: CurrentUser) -> str:
    """The weekly email as HTML, for the in-app preview. Sending comes later."""
    week = build_digest(user)
    html = templates.get_template("weekly_email.html").render(
        sections=[("Must see this week", week.must_see), ("Relevant to you", week.relevant)],
        app_url=APP_URL,
    )
    return html
