"""The home (UI lane B): the front page for one user (GET /digest), their saved papers (/saved)
and paper search (/search/papers).

- **The front page** covers the last 4 editions: today's items, and older ones only while
  they are hot enough, ordered by relevance to the user and hot (ranking.py, search_client.front).

- **Headlines and summaries** are written by Gemini once per paper and shared by every user, so
  the prompt holds only the paper's title and abstract, never anything about a user.
  GET /digest never waits for Gemini: it sends what is cached, else the title and the summary's
  first sentence, plus the ids still without texts. The page then asks POST /digest/texts to
  write those, and reloads.
- **Topics** come from lane A's catalog (tables `topics` and `user_topics`), of three kinds. A
  paper is on an arXiv category's topic when it is listed in that category; on a lab's when the
  lab is named in its title block (where the authors' affiliations are); on an area's when its
  closest passage is close to the area's name and other names, as /search compares a profile with
  the chunks. Each topic is compared with a load of items (a day's items that one run of index
  loaded) the first time a front page that shows one of them is opened by someone who follows it;
  the matches are kept in `item_topics`, the loads compared in `topic_runs`. Items loaded later
  the same day (announcements after papers) are a new load, so they are compared too.
- **Saved papers** are kept per user in `saved`.
The tables are created when the API starts (main.py), like the accounts tables.
"""

import json
import logging
import os
import re
import uuid
from datetime import date
from typing import Annotated

import accounts
import google.auth.exceptions
import httpx
import invites
import llm
import ranking
import search as retrieval
import search_client
from fastapi import APIRouter, Depends, HTTPException
from google.genai import errors as genai_errors
from models import Item, User, name_of
from pydantic import BaseModel, ConfigDict, Field
from users import get_current_user

log = logging.getLogger("home")
router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]  # FastAPI calls get_current_user

# The front page: a lead story and a grid of 12, which fills rows of 2, 3 or 4. search_client
# leaves out papers too far from the profile, so there are often fewer.
HOME_SIZE = 13
# A paper is on an area when its closest passage scores this much against the area's names. On the
# example day's 112 papers, judged from their titles: with names alone (12 areas), about 7 in 10
# papers above it were on the area, broad ones ("Evaluation") the noisiest; with a few other names
# each (4 areas), 22 in 26. Category and lab matches score 1.
TOPIC_MIN_SCORE = 0.60
# The papers kept per area and load, best first: far more than a day has above the cutoff.
TOPIC_KEEP = 50
SEARCH_LIMIT = 30  # papers a search returns

SCHEMA = """
-- No foreign key to items: index deletes and reloads a day's items, and the example papers of
-- mock mode aren't in items (as feedback, accounts.py).

-- A headline and a one-line summary per paper, written once by the suggestions model.
CREATE TABLE IF NOT EXISTS item_texts (
    item_id    text PRIMARY KEY,
    headline   text NOT NULL CHECK (char_length(headline) BETWEEN 1 AND 200),
    summary    text NOT NULL CHECK (char_length(summary) BETWEEN 1 AND 400),
    model      text NOT NULL,                 -- the Gemini model that wrote them
    created_at timestamptz NOT NULL DEFAULT now()
);

-- The papers whose texts a call to Gemini is writing now, so two pages opened at once don't pay
-- twice, whichever copies of the API serve them. A call deletes its claims when it ends.
CREATE TABLE IF NOT EXISTS item_text_claims (
    item_id    text PRIMARY KEY,
    owner      uuid NOT NULL,                 -- the call that holds it: only that call releases it
    claimed_at timestamptz NOT NULL DEFAULT now()
);

-- How close each day's papers are to each topic: the TOPIC_KEEP closest papers per topic and day.
CREATE TABLE IF NOT EXISTS item_topics (
    topic_id text NOT NULL,                   -- lane A's topics.topic_id, as text
    item_id  text NOT NULL,
    score    real NOT NULL,                   -- cosine similarity of the paper's closest passage
    PRIMARY KEY (topic_id, item_id)
);

-- The loads of items each topic was compared with: a day's items as one run of index loaded them.
CREATE TABLE IF NOT EXISTS topic_runs (
    topic_id text NOT NULL,
    day      date NOT NULL,
    run_id   text NOT NULL,                   -- items.run_id
    PRIMARY KEY (topic_id, day, run_id)
);

-- The papers each user saved.
CREATE TABLE IF NOT EXISTS saved (
    user_id  text NOT NULL REFERENCES users ON DELETE CASCADE,
    item_id  text NOT NULL,
    saved_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, item_id)
);
CREATE INDEX IF NOT EXISTS saved_item ON saved (item_id);  -- the hot score counts an item's
"""

# The topics a user follows (lane A's tables).
FOLLOWED_SQL = """
SELECT t.topic_id AS id, t.name, t.kind, t.aliases
FROM user_topics u JOIN topics t USING (topic_id)
WHERE u.user_id = %s
ORDER BY t.name
"""

# The loads of these items, of the front page's days, that each of these topics was not compared
# with yet. An older item keeps the topics it has: its passages may be gone, and its page must not
# wait for embed.
UNTAGGED_SQL = """
SELECT DISTINCT t.topic_id, i.day, i.run_id
FROM items i CROSS JOIN unnest(%(topics)s::text[]) AS t(topic_id)
WHERE i.item_id = ANY(%(ids)s) AND i.day = ANY(%(days)s)
  AND NOT EXISTS (SELECT FROM topic_runs r
                  WHERE r.topic_id = t.topic_id AND r.day = i.day AND r.run_id = i.run_id)
"""
TAGGED_SQL = "INSERT INTO topic_runs VALUES (%(topic)s, %(day)s, %(run)s) ON CONFLICT DO NOTHING"

# An area against one load's items: each item's closest chunk, the TOPIC_KEEP closest items.
TAG_AREA_SQL = """
INSERT INTO item_topics (topic_id, item_id, score)
SELECT %(topic)s, c.item_id, max(1 - (c.embedding <=> %(vector)s::vector))
FROM chunks c JOIN items i USING (item_id)
WHERE i.day = %(day)s AND i.run_id = %(run)s
GROUP BY c.item_id
ORDER BY 3 DESC
LIMIT %(keep)s
ON CONFLICT DO NOTHING
"""
# An arXiv category's topic (its id is the category's code): the load's papers listed in it.
TAG_CATEGORY_SQL = """
INSERT INTO item_topics (topic_id, item_id, score)
SELECT %(topic)s, item_id, 1 FROM items
WHERE day = %(day)s AND run_id = %(run)s AND %(topic)s = ANY(categories)
ON CONFLICT DO NOTHING
"""
# A lab: the load's items whose title block (their first chunk) names it, by any of its names.
TAG_LAB_SQL = """
INSERT INTO item_topics (topic_id, item_id, score)
SELECT DISTINCT %(topic)s, c.item_id, 1
FROM chunks c JOIN items i USING (item_id)
WHERE i.day = %(day)s AND i.run_id = %(run)s AND c.ord = 0
  AND c.tsv @@ ANY(ARRAY(SELECT phraseto_tsquery('english', n) FROM unnest(%(names)s::text[]) n))
ON CONFLICT DO NOTHING
"""

# These papers' topics among these, closest first.
ON_TOPICS_SQL = """
SELECT item_id, topic_id
FROM item_topics
WHERE item_id = ANY(%s) AND topic_id = ANY(%s) AND score >= %s
ORDER BY score DESC
"""

# Papers by words of their title, an author's name, or a topic's name (an arXiv category's, or one
# papers were matched with), over every indexed day: title matches first (ranked), then the newest.
# {topics} is filled only when lane A's table exists.
SEARCH_SQL = """
SELECT i.item_id
FROM items i, websearch_to_tsquery('english', %(q)s) AS query
WHERE to_tsvector('english', i.title) @@ query
   OR i.details ->> 'authors' ILIKE %(like)s
   {topics}
ORDER BY ts_rank(to_tsvector('english', i.title), query) DESC, i.day DESC, i.item_id
LIMIT %(limit)s
"""
SEARCH_TOPICS = """
   OR i.categories && ARRAY(SELECT topic_id FROM topics
                            WHERE kind = 'category' AND (name ILIKE %(like)s OR topic_id ILIKE %(like)s))
   OR i.item_id IN (SELECT it.item_id
                    FROM item_topics it JOIN topics t USING (topic_id)
                    WHERE it.score >= %(min)s AND (t.name ILIKE %(like)s
                          OR EXISTS (SELECT FROM unnest(t.aliases) a WHERE a ILIKE %(like)s)))
"""

# For Gemini: what a headline and a summary are. Only public paper text goes with it.
TEXTS_PROMPT = """You write the front page of a daily digest of new research papers, for \
researchers who skim it in the morning. For each paper you get its id, title and abstract. Write:
- headline: what the paper does or finds, as a news headline: a subject and a verb in the \
present tense, plain words, at most 90 characters. Say the result or the idea rather than \
rewording the title. No hype ("novel", "groundbreaking"), no question, no colon, no full stop \
at the end. For example: "ColBERTv2 shrinks late-interaction indexes several-fold", or \
"Qwen3 Embedding turns Qwen3 into embedding and reranking models".
- summary: one sentence that adds what the headline leaves out, such as the method, the data or \
the main number, at most 160 characters.
Use only what the abstract says. Keep the paper's own names for its models and datasets. Write \
any math as LaTeX between $ signs."""
TEXTS_SCHEMA = {
    "type": "object",
    "properties": {
        "papers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "headline": {"type": "string"},
                    "summary": {"type": "string"},
                },
                "required": ["id", "headline", "summary"],
            },
        }
    },
    "required": ["papers"],
}

# A sentence ends at . ! or ? followed by a space and a capital letter.
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")

# How long a claim on a paper's texts holds (item_text_claims). A call to Gemini lasts at most 3
# tries of 2 minutes and the waits between them (llm.py), so an older claim was left by a copy of
# the API that stopped mid-call: another call may take it.
CLAIM_SECONDS = 600
# Claim each of these papers that no call holds, or whose claim is too old. One statement, so of
# two calls made at once only one gets a paper.
CLAIM_SQL = """
INSERT INTO item_text_claims (item_id, owner)
SELECT DISTINCT id, %(owner)s::uuid FROM unnest(%(ids)s::text[]) AS id
ON CONFLICT (item_id) DO UPDATE SET owner = EXCLUDED.owner, claimed_at = now()
WHERE item_text_claims.claimed_at < now() - make_interval(secs => %(seconds)s)
RETURNING item_id
"""


class Topic(BaseModel):
    """A topic from lane A's catalog. Its kind and other names are only for matching papers."""

    id: str
    name: str
    kind: str = Field("area", exclude=True)  # "area", "category" (an arXiv category) or "lab"
    aliases: list[str] = Field(default_factory=list, exclude=True)  # "RAG", "dense retrieval"


class TopicToday(Topic):
    """A topic the user follows, with how many of today's picks are on it."""

    count: int


class Source(BaseModel):
    """Where items come from, with how many of today's picks."""

    id: str  # "arxiv", the start of the items' ids
    name: str  # "arXiv" (models.SOURCE_NAMES)
    count: int


class Card(Item):
    """An item as the home, Saved and search show it."""

    headline: str  # written for skimming; the title until Gemini has written one
    # The topics the user follows that it is on, closest first.
    topics: list[Topic] = Field(default_factory=list)
    why: str | None = None  # why it is on the front page, one sentence
    saved: bool = False


class FrontPage(BaseModel):
    """GET /digest: the user's picks of the last 4 editions, best first, and what the filters
    need."""

    date: str  # today: the newest edition that has papers (ranking.py); older picks say their day
    has_profile: bool  # without one there is nothing to rank by
    relevant: list[Card]  # the picks, after the source and topic filters
    sources: list[Source]  # counted before the filters
    topics: list[TopicToday]  # the topics the user follows, counted before the filters
    texts_pending: list[str]  # picks whose texts Gemini can still write (POST /digest/texts)


class PaperIds(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=HOME_SIZE)


class PaperSearch(BaseModel):
    """Sent in the body, as /search's profile: the API's access log then holds no query."""

    model_config = ConfigDict(str_strip_whitespace=True)

    q: str = Field(min_length=1, max_length=200)


class Papers(BaseModel):
    items: list[Card]


def create_tables() -> None:
    """Create the home's tables if they don't exist (main.py, at startup)."""
    with retrieval.connect() as conn:
        conn.execute(SCHEMA)


def delete_user(conn, user_id: str) -> None:
    """Delete what the home keeps about a user: their saved papers (DELETE /me, lane D)."""
    conn.execute("DELETE FROM saved WHERE user_id = %s", (user_id,))


def _exists(conn, table: str) -> bool:
    """Whether a table exists: lane A's topics tables may not, yet."""
    return conn.execute("SELECT to_regclass(%s) AS name", (table,)).fetchone()["name"] is not None


def texts(item_ids: list[str]) -> dict[str, tuple[str, str]]:
    """The written headline and summary of these papers, by id; papers without are left out."""
    with retrieval.connect() as conn:
        rows = conn.execute(
            "SELECT item_id, headline, summary FROM item_texts WHERE item_id = ANY(%s)",
            (item_ids,),
        ).fetchall()
    return {row["item_id"]: (row["headline"], row["summary"]) for row in rows}


def saved_ids(user_id: str, item_ids: list[str] | None = None) -> list[str]:
    """The papers the user saved, newest first: all of them, or those among item_ids."""
    with retrieval.connect() as conn:
        rows = conn.execute(
            "SELECT item_id FROM saved WHERE user_id = %s AND (%s::text[] IS NULL OR "
            "item_id = ANY(%s)) ORDER BY saved_at DESC, item_id",
            (user_id, item_ids, item_ids),
        ).fetchall()
    return [row["item_id"] for row in rows]


def store_texts(rows: list[tuple[str, str, str]], model: str) -> None:
    """Keep written (id, headline, summary) rows. A paper written meanwhile keeps its first texts."""
    with retrieval.connect() as conn:
        for row in rows:
            conn.execute("INSERT INTO item_texts (item_id, headline, summary, model) "
                         "VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING", (*row, model))  # fmt: skip


def claim(item_ids: list[str], owner: uuid.UUID) -> list[str]:
    """Claim these papers' texts for one call to Gemini (`owner`): the ids it got. A paper another
    call is writing is left out."""
    with retrieval.connect() as conn:
        rows = conn.execute(CLAIM_SQL, {"ids": item_ids, "owner": owner, "seconds": CLAIM_SECONDS})
        return [row["item_id"] for row in rows]


def release(owner: uuid.UUID) -> None:
    """Drop a call's claims, and only its own: a claim another call took over stays."""
    with retrieval.connect() as conn:
        conn.execute("DELETE FROM item_text_claims WHERE owner = %s", (owner,))


def in_window(item_ids: list[str]) -> list[str]:
    """The ids among these of the items the front page can show (ranking.py's window): Gemini
    writes texts for those only, so the platform pays at most for the window's items that are
    read, each once. All of them in mock mode, whose papers have no day."""
    if os.environ.get("SEARCH_MODE") != "live":
        return item_ids
    with retrieval.connect() as conn:
        window = ranking.days(conn).window
        rows = conn.execute("SELECT item_id FROM items WHERE item_id = ANY(%s) AND day = ANY(%s)",
                            (item_ids, window))  # fmt: skip
        found = {row["item_id"] for row in rows}
    return [i for i in item_ids if i in found]


def save_paper(user: User, item_id: str) -> None:
    """Save a paper for the user. Saving it again changes nothing."""
    with retrieval.connect() as conn, conn.transaction():  # a failed save leaves no new user row
        accounts._add_user(conn, user)
        conn.execute("INSERT INTO saved (user_id, item_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                     (user.id, item_id))  # fmt: skip


def unsave_paper(user_id: str, item_id: str) -> None:
    """Remove a paper from the user's saved ones."""
    with retrieval.connect() as conn:
        conn.execute("DELETE FROM saved WHERE user_id = %s AND item_id = %s", (user_id, item_id))


def followed_topics(user_id: str) -> list[Topic]:
    """The topics the user follows, by name; none while lane A's tables don't exist."""
    with retrieval.connect() as conn:
        if not _exists(conn, "user_topics"):
            return []
        return [Topic(**row) for row in conn.execute(FOLLOWED_SQL, (user_id,))]


def topics_on(item_ids: list[str], topics: list[Topic]) -> dict[str, list[Topic]]:
    """Each item's topics among these, closest first. The loads of these items in the front page's
    window (ranking.py) that a topic was not yet compared with are compared first (an area: one
    embedding, by the embed service, as /search). None in mock mode, which has no chunks."""
    if os.environ.get("SEARCH_MODE") != "live":
        return {}
    by_id = {topic.id: topic for topic in topics}
    with retrieval.connect() as conn:
        days = ranking.days(conn).window
        params = {"ids": item_ids, "topics": list(by_id), "days": days}
        todo = conn.execute(UNTAGGED_SQL, params).fetchall()
    # Areas are embedded with no connection held: waking embed can take two minutes.
    pending = {row["topic_id"] for row in todo}
    vectors = {t.id: retrieval.embed_profile(", ".join([t.name, *t.aliases]))  # "Retrieval, RAG"
               for t in topics if t.id in pending and t.kind not in ("category", "lab")}  # fmt: skip
    with retrieval.connect() as conn:
        for row in todo:
            topic = by_id[row["topic_id"]]
            params = {"topic": topic.id, "day": row["day"], "run": row["run_id"]}
            with conn.transaction():  # a load is marked compared only with its matches kept
                if topic.kind == "category":
                    conn.execute(TAG_CATEGORY_SQL, params)
                elif topic.kind == "lab":
                    conn.execute(TAG_LAB_SQL, params | {"names": [topic.name, *topic.aliases]})
                else:
                    vector = str(vectors[topic.id])
                    conn.execute(TAG_AREA_SQL, params | {"vector": vector, "keep": TOPIC_KEEP})
                conn.execute(TAGGED_SQL, params)
        rows = conn.execute(ON_TOPICS_SQL, (item_ids, list(by_id), TOPIC_MIN_SCORE)).fetchall()
    found: dict[str, list[Topic]] = {}
    for row in rows:
        found.setdefault(row["item_id"], []).append(by_id[row["topic_id"]])
    return found


def matching_ids(q: str) -> list[str]:
    """The ids of the indexed papers whose title, an author or a topic matches q, best first."""
    like = "%" + re.sub(r"([%_\\])", r"\\\1", q) + "%"  # q's own % and _ are not wildcards
    params = {"q": q, "like": like, "min": TOPIC_MIN_SCORE, "limit": SEARCH_LIMIT}
    with retrieval.connect() as conn:
        topics = SEARCH_TOPICS if _exists(conn, "topics") else ""
        return [row["item_id"] for row in conn.execute(SEARCH_SQL.format(topics=topics), params)]


def first_sentence(text: str) -> str:
    """The summary until Gemini has written one: the first sentence of the abstract's start."""
    return SENTENCE_END.split(" ".join(text.split()), maxsplit=1)[0]


def why(item: Item, topics: list[Topic]) -> str:
    """Why a pick is on the front page: a topic the user follows, else their description."""
    if topics:
        return f"You follow {topics[0].name}."
    # Live mode's reason names the closest passage's place, "Closest passage: 4 Experiments >
    # 4.2 Baselines" (search_client.py, ADR 0035): its last heading is enough.
    reason = item.reason_short or ""
    where = reason.removeprefix("Closest passage: ").split(" > ")[-1]
    if reason.startswith("Closest passage: ") and where != "the title block":
        return f"Close to your research description, in “{where}”."
    return "Close to your research description."


def cards(user: User, items: list[Item], topics: dict[str, list[Topic]] | None = None,
          picks: bool = False) -> list[Card]:  # fmt: skip
    """The papers as cards, with their texts, the user's vote and whether they saved them.
    picks: they are the user's picks of the front page, so each says why."""
    ids = [item.id for item in items]
    written = texts(ids)
    votes = accounts.get_votes(user.id, ids)
    saved = set(saved_ids(user.id, ids))
    topics = topics or {}
    result = []
    for item in items:
        headline, summary = written.get(item.id, (item.title, first_sentence(item.summary)))
        on = topics.get(item.id, [])
        result.append(Card(**item.model_dump(exclude={"summary", "vote", "source_name"}),
                           summary=summary, headline=headline, topics=on,
                           why=why(item, on) if picks else None, vote=votes.get(item.id),
                           saved=item.id in saved))  # fmt: skip
    return result


def front_page(user: User, source: str | None = None, topic: str | None = None) -> FrontPage:
    """The user's picks, with the counts the filters show, then filtered."""
    profile = accounts.get_profile(user.id)
    # Without a profile there is nothing to rank by: an empty query would return arbitrary papers.
    if profile:
        window, found = search_client.front(profile.interests, user.id, HOME_SIZE)
        day = (window.today or date.today()).isoformat()
    else:
        day, found = search_client.day(), []
    picks = [item for item, _, _ in found]
    followed = followed_topics(user.id)
    on = topics_on([p.id for p in picks], followed) if picks and followed else {}
    shown = cards(user, picks, on, picks=True)

    sources = [Source(id=s, name=name_of(s), count=sum(c.source == s for c in shown))
               for s in dict.fromkeys(c.source for c in shown)]  # fmt: skip
    counts = [TopicToday(**t.model_dump(), count=sum(t in c.topics for c in shown))
              for t in followed]  # fmt: skip
    # The picks still showing their title as headline, which Gemini can write. The texts are
    # shared by every reader, so the platform pays for them, not this reader (invites.py): none
    # are pending once its limit for the day is spent.
    gemini = llm.available("suggest", invites.PLATFORM)
    pending = [c.id for c in shown if c.headline == c.title] if gemini else []
    if source:
        shown = [c for c in shown if c.source == source]
    if topic:
        shown = [c for c in shown if any(t.id == topic for t in c.topics)]
    return FrontPage(date=day, has_profile=profile is not None, relevant=shown, sources=sources,
                     topics=counts, texts_pending=pending)  # fmt: skip


def write_texts(items: list[Item]) -> int:
    """Have Gemini write the missing headlines and summaries of these papers, in one call charged
    to the platform, and keep them. Returns how many were written; 0 without Gemini, once the
    platform's limit for the day is spent, or when the call fails, so the page keeps its
    fallbacks."""
    owner = uuid.uuid4()
    claimed = claim([i.id for i in items], owner)
    try:
        # Read once the papers are claimed: a call that just ended kept its texts before it
        # released them, so they are seen here.
        written = texts(claimed)
        todo = [i for i in items if i.id in claimed and i.id not in written]
        if not todo:
            return 0
        papers = [{"id": i.id, "title": i.title, "abstract": i.abstract} for i in todo]
        # A cap, so the credit held before the call is its most: 13 headlines and summaries,
        # thinking included, take far less.
        answer = llm.generate("suggest", json.dumps(papers, ensure_ascii=False),
                              system=TEXTS_PROMPT, schema=TEXTS_SCHEMA,
                              max_output_tokens=llm.RESERVE_OUTPUT,
                              user_id=invites.PLATFORM)  # fmt: skip
        wanted = {i.id for i in todo}
        rows = [(p["id"], p["headline"].strip().rstrip("."), p["summary"].strip())
                for p in json.loads(answer)["papers"] if p["id"] in wanted]  # fmt: skip
        rows = [r for r in rows if 0 < len(r[1]) <= 200 and 0 < len(r[2]) <= 400]
        store_texts(rows, os.environ.get("SUGGEST_MODEL", ""))
        return len(rows)
    except llm.Unavailable:  # no key, or the platform's day is spent (llm.NotAllowed)
        return 0
    # Gemini refused or is down (its errors, the network, the key), or answered malformed JSON.
    except (genai_errors.APIError, httpx.HTTPError, google.auth.exceptions.GoogleAuthError,
            ValueError, KeyError, TypeError, AttributeError) as error:  # fmt: skip
        log.warning("texts not written for %d papers: %s", len(todo), type(error).__name__)
        return 0
    finally:
        release(owner)


def search_papers(q: str) -> list[Item]:
    """Papers whose title, an author or a topic matches q, over every indexed day."""
    if os.environ.get("SEARCH_MODE") != "live":
        # Mock mode's example papers (its search returns them all): q in a title or an author.
        needle = q.casefold()
        papers = search_client.must_see(100) + search_client.search(q, 100)
        return [i for i in papers
                if needle in i.title.casefold() or any(needle in a.casefold() for a in i.authors)]  # fmt: skip
    return search_client.get_items(matching_ids(q))


@router.get("/digest")
def digest(user: CurrentUser, source: str | None = None, topic: str | None = None) -> FrontPage:
    """Today's front page for the signed-in user: their picks, optionally of one source or topic."""
    return front_page(user, source, topic)


@router.post("/digest/texts")
def digest_texts(request: PaperIds, user: CurrentUser) -> dict:
    """Write the missing headlines and summaries of these papers (the ids GET /digest gave), if
    the front page can show them."""
    return {"written": write_texts(search_client.get_items(in_window(request.ids)))}


@router.get("/saved")
def saved(user: CurrentUser) -> Papers:
    """The user's saved papers, last saved first."""
    return Papers(items=cards(user, search_client.get_items(saved_ids(user.id))))


@router.put("/saved/{item_id}", status_code=204)
def save(item_id: str, user: CurrentUser) -> None:
    """Save a paper. Saving it again changes nothing."""
    if not search_client.get_items([item_id]):
        raise HTTPException(status_code=404, detail="No such item")
    save_paper(user, item_id)


@router.delete("/saved/{item_id}", status_code=204)
def unsave(item_id: str, user: CurrentUser) -> None:
    """Remove a paper from the saved ones."""
    unsave_paper(user.id, item_id)


@router.post("/search/papers")
def search_route(request: PaperSearch, user: CurrentUser) -> Papers:
    """Papers by title, author or topic, over every indexed day."""
    found = search_papers(request.q)
    log.info("paper search of %d characters: %d papers", len(request.q), len(found))
    return Papers(items=cards(user, found))
