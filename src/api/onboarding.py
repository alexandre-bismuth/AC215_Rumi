"""Onboarding's routes: what users share about their work (/sources…) and the topics they
follow (/topics…), for the welcome steps, /topics and the account pages.

After every change, the user's profile text is written again into profiles.interests, the text
the digest's search embeds (accounts.py, search_client.py): their description, then the topics
they follow, then the summary of their sources. Its parts have their own lengths, so together
they stay under the 512 tokens the embedding model reads.

The profiles row is made only by step 2's "Build my front page" (PUT /topics/followed), so
GET /profile answers 404, and the app keeps sending the user to /welcome, until onboarding is done.
Later changes update it; removing everything removes it, and the app sends them back.
"""

import asyncio
import logging
from typing import Annotated
from urllib.parse import unquote

import accounts
import connectors
import search
import sources
import topics
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from models import User
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from users import get_current_user

log = logging.getLogger("onboarding")
router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]

TOPICS_MAX = 500  # characters of topic names in the profile text

# Only the text changes here. A new text makes the stored vector stale, as in accounts.py.
CREATE_PROFILE = """
INSERT INTO profiles (user_id, interests) VALUES (%(user_id)s, %(text)s)
ON CONFLICT (user_id) DO UPDATE
SET interests = excluded.interests, updated_at = now(), interests_at = now(),
    embedding = NULL, embedding_model = NULL
WHERE profiles.interests IS DISTINCT FROM excluded.interests
"""
UPDATE_PROFILE = """
UPDATE profiles
SET interests = %(text)s, updated_at = now(), interests_at = now(),
    embedding = NULL, embedding_model = NULL
WHERE user_id = %(user_id)s AND interests IS DISTINCT FROM %(text)s
"""


def create_tables() -> None:
    """Create this lane's tables (after accounts', which they reference) and load the catalog."""
    with search.connect() as conn, conn.transaction():
        topics.create_tables(conn)
        sources.create_tables(conn)


def delete_user(conn, user_id: str) -> None:
    """Remove the user's sources, summary and topics, in the caller's transaction (DELETE /me)."""
    sources.delete_rows(conn, user_id)
    topics.delete_rows(conn, user_id)


def profile_text(conn, user_id: str) -> str:
    """The description, the topics followed (as many as fit), then the sources' summary."""
    parts = [sources.description(conn, user_id)]
    names: list[str] = []
    for topic in topics.followed(conn, user_id):
        if len(", ".join([*names, topic.name])) > TOPICS_MAX:
            break
        names.append(topic.name)
    if names:
        parts.append(f"Topics I follow: {', '.join(names)}.")
    stored = sources.summary(conn, user_id)
    if stored and sources.count(
        conn, user_id
    ):  # the summary is of the sources, not the description
        parts.append(stored["summary"])
    return "\n\n".join(part for part in parts if part)


def save_profile_text(conn, user_id: str, create: bool = False) -> None:
    """Write the profile text: into the existing profile, or into a new one when `create` (the end
    of onboarding). An empty text removes the profile."""
    text = profile_text(conn, user_id)
    if text:
        conn.execute(
            CREATE_PROFILE if create else UPDATE_PROFILE, {"user_id": user_id, "text": text}
        )
    else:
        conn.execute("DELETE FROM profiles WHERE user_id = %s", (user_id,))


def change(user: User, write, refresh: bool = False, finish: bool = False):
    """Run write(conn) for the user, then save their profile text; returns what write returned.

    refresh: their description or sources changed, so the summary and suggestions are made
    again (sources.refresh), between two connections so none is held while Gemini answers.
    finish: this ends onboarding, so the profile is made if there is none.
    """
    with search.connect() as conn, conn.transaction():
        accounts._add_user(conn, user)  # the user's row, if this is their first write
        result = write(conn)
    if refresh:
        sources.refresh(user.id)
    with search.connect() as conn, conn.transaction():
        save_profile_text(conn, user.id, create=finish)
    return result


# --- Topics ---


class TopicChoice(topics.Topic):
    followed: bool


class Followed(BaseModel):
    ids: list[str] = Field(max_length=200)


class StepTwo(topics.Picks):
    based_on: list[str]  # what the suggestions were made from: "cv-2026.pdf", "your description"


@router.get("/topics")
def list_topics(user: CurrentUser) -> list[TopicChoice]:
    """The whole catalog, with what the user follows (the /topics page)."""
    with search.connect() as conn:
        return topics.all_topics(conn, user.id)


@router.get("/topics/search")
def search_topics(
    q: Annotated[str, Query(min_length=1, max_length=100)], user: CurrentUser
) -> list[topics.Topic]:
    """Topics matching what the user types: "quantum" finds "Quantum mechanics"."""
    with search.connect() as conn:
        return topics.search(conn, q.strip())


@router.get("/topics/followed")
def followed_topics(user: CurrentUser) -> list[topics.Topic]:
    with search.connect() as conn:
        return topics.followed(conn, user.id)


@router.get("/topics/picks")
def topic_picks(user: CurrentUser) -> StepTwo:
    """Step 2: suggested topics, hottest, labs, nearby. Makes the suggestions if they're stale."""
    stored = sources.refresh(user.id)  # before taking a connection: it may wait for Gemini
    with search.connect() as conn:
        shared = sources.texts(conn, user.id)
        # Labs are selected for the user only when Gemini suggested them: a keyword can be a
        # name in passing ("MIT License", "Apple Silicon").
        picks = topics.picks(conn, user.id, stored["suggested"], select_labs=bool(stored["model"]))
        based_on = [s["title"] for s in shared if s["kind"] != "description"]
        if sources.description(conn, user.id):
            based_on.append("your description")
    return StepTwo(**picks.model_dump(), based_on=based_on)


def check_topics(conn, ids: list[str]) -> None:
    unknown = set(ids) - topics.known(conn, ids)
    if unknown:
        raise HTTPException(status_code=422, detail=f"Unknown topics: {', '.join(sorted(unknown))}")


@router.put("/topics/followed")
def set_followed(body: Followed, user: CurrentUser) -> list[topics.Topic]:
    """Follow exactly these topics: step 2's "Build my front page", which ends onboarding."""
    ids = list(dict.fromkeys(body.ids))

    def write(conn):
        check_topics(conn, ids)
        topics.set_followed(conn, user.id, ids)

    change(user, write, finish=True)
    return followed_topics(user)


@router.put("/topics/followed/{topic_id}")
def follow(topic_id: str, user: CurrentUser) -> list[topics.Topic]:
    def write(conn):
        check_topics(conn, [topic_id])
        topics.follow(conn, user.id, topic_id)

    change(user, write)
    return followed_topics(user)


@router.delete("/topics/followed/{topic_id}")
def unfollow(topic_id: str, user: CurrentUser) -> list[topics.Topic]:
    change(user, lambda conn: topics.unfollow(conn, user.id, topic_id))
    return followed_topics(user)


# --- Sources ---


class Source(BaseModel):
    id: int
    kind: str
    title: str
    detail: str
    url: str | None


class Sources(BaseModel):
    description: str
    sources: list[Source]
    limit: int  # the most sources a user can have


class Description(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    text: str = Field(max_length=sources.DESCRIPTION_MAX)  # empty removes it


class Account(BaseModel):
    value: str = Field(min_length=1, max_length=500)  # a link


class Author(BaseModel):
    id: str = Field(min_length=1, max_length=20)  # a Semantic Scholar author id, from the search


class AuthorMatch(BaseModel):
    id: str
    name: str
    affiliations: list[str]
    papers: int
    h_index: int


class Notes(BaseModel):
    title: str = Field(min_length=1, max_length=200)  # the folder's name
    text: str = Field(min_length=1, max_length=400_000)  # the notes, cut to MAX_TEXT here
    notes: int = Field(ge=1)  # how many notes it holds


@router.get("/sources")
def list_sources(user: CurrentUser) -> Sources:
    with search.connect() as conn:
        return Sources(
            description=sources.description(conn, user.id),
            sources=sources.listed(conn, user.id),
            limit=sources.MAX_SOURCES,
        )


@router.put("/sources/description")
def set_description(body: Description, user: CurrentUser) -> Sources:
    """Step 1's "In your own words"; empty removes it."""
    change(user, lambda conn: sources.set_description(conn, user.id, body.text), refresh=True)
    return list_sources(user)


FULL = f"You have {sources.MAX_SOURCES} sources, the most Rumi keeps: remove one first."


def check_room(user: User, replacing: str | None = None) -> None:
    """Refuse a new source past the limit, before fetching anything. An account connected again
    (`replacing` its kind) may replace what was read from it, so it isn't refused here: save()
    counts again once it knows."""
    with search.connect() as conn:
        same_kind = "SELECT 1 AS found FROM sources WHERE user_id = %s AND kind = %s"
        if replacing and conn.execute(same_kind, (user.id, replacing)).fetchone():
            return
        if sources.count(conn, user.id) >= sources.MAX_SOURCES:
            raise HTTPException(409, FULL)


def save(user: User, kind: str, read: connectors.Read, replace: bool = False) -> Source:
    """Save what was read. `replace`: an account, whose earlier read of the same name goes. Past
    the limit (another author, another workspace), nothing is saved."""
    store = sources.replace if replace else sources.add

    def write(conn):
        row = store(conn, user.id, kind, read.title, read.detail, read.text, read.url)
        if sources.count(conn, user.id) > sources.MAX_SOURCES:
            raise HTTPException(409, FULL)  # rolls the transaction back
        return row

    row = change(user, write, refresh=True)
    log.info("source added: %s, %d characters", kind, len(read.text))  # never the text or link
    return Source(**row)


def read_and_save(user: User, kind: str, reader, value: str) -> Source:
    """Read a source with one of the connectors, then save it; its error message is a 422."""
    check_room(user)
    try:
        read = reader(value)
    except connectors.SourceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return save(user, kind, read)


class AuthorSearch(BaseModel):
    q: str = Field(min_length=1, max_length=200)  # a name, or an author page's link


@router.post("/sources/scholar/search")
def search_scholar(body: AuthorSearch, user: CurrentUser) -> list[AuthorMatch]:
    """Semantic Scholar's authors matching a name, or the one a pasted author link names. A POST:
    the name stays out of the URL, which access logs keep."""
    try:
        return connectors.scholar_search(body.q)
    except connectors.SourceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None


@router.post("/sources/scholar")
def add_scholar(body: Author, user: CurrentUser) -> Source:
    """The author the user picked as themselves: their papers' titles and abstracts. Picking
    the same author again reads them again."""
    check_room(user, replacing="scholar")
    try:
        read = connectors.scholar(body.id)
    except connectors.SourceError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return save(user, "scholar", read, replace=True)


@router.post("/sources/link")
def add_link(body: Account, user: CurrentUser) -> Source:
    """Any public page or PDF: a website, a lab page, a blog."""
    return read_and_save(user, "link", connectors.link, body.value)


@router.post("/sources/notes")
def add_notes(body: Notes, user: CurrentUser) -> Source:
    """Notes read in the browser from a folder (an Obsidian vault): only their text is sent."""
    check_room(user)
    detail = connectors.plural(body.notes, "note")
    return save(user, "obsidian", connectors.Read(body.title, detail, connectors.clean(body.text)))


# Uploads read at once: each holds up to 20 MB, and more while it is parsed, on one instance.
UPLOADS_AT_ONCE = asyncio.Semaphore(2)


@router.post("/sources/file")
async def add_file(
    request: Request,
    user: CurrentUser,
    x_file_name: Annotated[str, Header()] = "document.pdf",
) -> Source:
    """A document sent as the request body: PDF, Word, PowerPoint, OpenDocument, text, Markdown,
    LaTeX or HTML (connectors.read_file). Read in memory, cut off past MAX_FILE_BYTES; only its
    text is kept. The name comes in a header, not the URL, which access logs keep."""
    if int(request.headers.get("content-length") or 0) > connectors.MAX_FILE_BYTES:
        raise HTTPException(413, "This file is over 20 MB.")
    await run_in_threadpool(check_room, user)
    try:
        await asyncio.wait_for(UPLOADS_AT_ONCE.acquire(), timeout=30)
    except TimeoutError:
        raise HTTPException(
            503, "Rumi is reading many files right now. Try again in a minute."
        ) from None
    try:
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > connectors.MAX_FILE_BYTES:
                raise HTTPException(413, "This file is over 20 MB.")
        name = unquote(x_file_name).replace("\\", "/").rsplit("/", 1)[-1][:200] or "document.pdf"
        try:
            read = await run_in_threadpool(connectors.read_file, body, name)  # not copied
        except connectors.SourceError as error:
            raise HTTPException(status_code=422, detail=str(error)) from None
    finally:
        UPLOADS_AT_ONCE.release()
    return await run_in_threadpool(save, user, "file", read)


@router.delete("/sources/{source_id}")
def remove_source(source_id: int, user: CurrentUser) -> Sources:
    removed = change(user, lambda conn: sources.remove(conn, user.id, source_id), refresh=True)
    if not removed:
        raise HTTPException(status_code=404, detail="No such source")
    return list_sources(user)
