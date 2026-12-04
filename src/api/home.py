"""The home (UI lane B): the front page for one user (GET /digest), their saved papers (/saved)
and paper search (/search/papers).

- **The front page** covers the last 4 editions: today's items, and older ones only while
  they are hot enough, ordered by relevance to the user and hot (ranking.py, search_client.front).

- **Headlines and summaries** are written by Gemini once per item and shared by every user, so
  the prompt holds only the item's own text, never anything about a user: a paper's title and
  abstract (13 papers a call), or an announcement's title and text, from which Gemini also writes
  3 or 4 takeaways (one announcement a call). They are charged to the platform. An announcement's
  type comes from its source step (items.details), not from here.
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
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Annotated

import accounts
import google.auth.exceptions
import httpx
import invites
import llm
import psycopg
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

-- An announcement's 3 or 4 takeaways, written with its headline and summary; NULL for a paper.
-- Added only where missing: ALTER TABLE locks the table even when it has nothing to do, and every
-- copy of the API runs this at startup.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM information_schema.columns WHERE table_schema = current_schema()
                   AND table_name = 'item_texts' AND column_name = 'takeaways') THEN
        ALTER TABLE item_texts ADD COLUMN takeaways text[]
            CHECK (cardinality(takeaways) BETWEEN 3 AND 4);
    END IF;
END $$;

-- How many of Gemini's answers for an item were rejected (malformed, out of bounds, blocked):
-- after TEXT_TRIES, no call is made for it again and it keeps its fallback texts.
CREATE TABLE IF NOT EXISTS item_text_failures (
    item_id   text PRIMARY KEY,
    failures  int NOT NULL,
    failed_at timestamptz NOT NULL DEFAULT now()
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

# For Gemini: an announcement's headline, summary and takeaways, from its own text only. Tuned on
# 18 real announcements, then run on 19 it had never seen: the 65 numbers it stated were all in
# the source text (numbers only were checked); about 25 s and 2.5 cents an announcement. Changed
# since: no type (the source step stores it, in items.details), and literal dollars as \$, so a
# price and math in one point both render.
ANNOUNCEMENT_PROMPT = """You write the front page of a daily digest of AI research news, for researchers who skim it in the morning. You get one announcement from a lab or a company: its source, its title and its full text. Most readers will never open the post, so what you write must stand in for it. Write:
- headline: what was found, released or decided, as a news headline: a subject and a verb in the present tense, plain words, at most 90 characters. Say the result rather than rewording the title. If it carries a number, the number must be the main result, and the headline must say what it measures. No hype ("groundbreaking", "revolutionary", "most capable", "uniquely", "first-ever"), no question, no colon, no full stop at the end.
- summary: one sentence that adds what the headline leaves out, such as the method, the data or the main number, at most 160 characters.
- takeaways: 3 or 4 points a researcher would repeat to a colleague, each one full sentence of at most 125 characters, in this order:
  1. The one thing to remember: the main finding, or what was released and what someone can now do with it. Everyday words only, so that a researcher from another subfield understands it at once: no term of art, no acronym, no name the reader hasn't met.
  2. The evidence: the strongest result, with its number, its unit and what it is compared to.
  3. If it matters to the reader: how it works in one line, or what is available and how (weights, API, code, paper, licence, price, date).
  4. The main limit or caveat, if the text itself states one. Leave this point out rather than invent one.
  One idea per point, and at most two numbers in a point. A point never repeats the headline or the summary. When the text lists many methods, features or partners, don't list them: say what they have in common and give the strongest one.
Use only what the text says: never add a number, a name or a claim that isn't in it. Report the company's claims as its claims when they can't be checked from the text ("OpenAI says ..."). Keep the announcement's own names for models, datasets and benchmarks, but explain in a few words any name a reader wouldn't know. Leave out thanks, quotes from executives, calls to action and anything that sells rather than informs: the same ban on hype holds for the summary and the points. When the announcement is about an event (a suspension, a return, a decision), the first point says what happened and when. Write any math as LaTeX between $ signs, and a dollar sign that is not math as \\$ (\\$1.50 per hour)."""
ANNOUNCEMENT_SCHEMA = {
    "type": "object",
    "properties": {
        "headline": {"type": "string"},
        "summary": {"type": "string"},
        "takeaways": {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 4},
    },
    "required": ["headline", "summary", "takeaways"],
}
# Nothing is written from less of an announcement's text: such a page holds a title and a link,
# not an announcement (2 of the 19 unseen pages above had 47 and 76 characters).
ANNOUNCEMENT_MIN_CHARS = 500
ANNOUNCEMENT_MAX_CHARS = 24_000  # of its text sent, as measured: ~6,000 tokens
TAKEAWAY_CHARS = 300  # the prompt asks for 125; the longest measured was 126
# Calls to Gemini at once for one page: two at once passed the rate limit where six did not.
TEXT_CALLS = 2
# Announcements one POST /digest/texts writes; the next load takes the rest. With TEXT_CALLS at
# once, the papers' call and 4 announcements take 3 rounds of the slowest measured call (25 s):
# 75 s, under the page's 90 s wait for the API (frontend/lib/api.js).
ANNOUNCEMENTS_PER_POST = 4
# Rejected answers after which an item is not asked for again: each was paid for, and a page
# load or a replayed POST would otherwise pay again forever.
TEXT_TRIES = 2
FAILED_SQL = "SELECT item_id FROM item_text_failures WHERE item_id = ANY(%s) AND failures >= %s"
FAILURE_SQL = """
INSERT INTO item_text_failures (item_id, failures) SELECT unnest(%s::text[]), 1
ON CONFLICT (item_id) DO UPDATE
SET failures = item_text_failures.failures + 1, failed_at = now()
"""
# An announcement's texts, over a paper's kind of texts (headline and summary only), never over
# its own.
ANNOUNCEMENT_TEXTS_SQL = """
INSERT INTO item_texts (item_id, headline, summary, takeaways, model)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (item_id) DO UPDATE
SET headline = EXCLUDED.headline, summary = EXCLUDED.summary, takeaways = EXCLUDED.takeaways,
    model = EXCLUDED.model, created_at = now()
WHERE item_texts.takeaways IS NULL
"""
# An announcement's text: its chunks, in order (its body; `abstract` holds only its lead).
BODY_SQL = "SELECT text FROM chunks WHERE item_id = %s ORDER BY ord"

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
    # An announcement's 3 or 4 points a researcher would repeat, once Gemini has written them; []
    # for a paper.
    takeaways: list[str] = Field(default_factory=list)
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


def announcement_texts(item_ids: list[str]) -> dict[str, list[str]]:
    """The written takeaways of these announcements, by id; others are left out."""
    if not item_ids:
        return {}
    with retrieval.connect() as conn:
        rows = conn.execute("SELECT item_id, takeaways FROM item_texts WHERE item_id = ANY(%s) "
                            "AND takeaways IS NOT NULL", (item_ids,)).fetchall()  # fmt: skip
    return {row["item_id"]: row["takeaways"] for row in rows}


def body(item: Item) -> str:
    """An announcement's text, for Gemini: its chunks, or its lead without any (mock mode)."""
    if os.environ.get("SEARCH_MODE") != "live":
        return item.abstract
    with retrieval.connect() as conn:
        chunks = [row["text"] for row in conn.execute(BODY_SQL, (item.id,))]
    return "\n\n".join(chunks) or item.abstract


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


def store_announcement_texts(rows: list[tuple[str, str, str, list[str]]], model: str) -> None:
    """Keep written (id, headline, summary, takeaways) rows of announcements. One written
    meanwhile keeps its first texts; one written as a paper's, before announcements had their
    own, is replaced."""
    with retrieval.connect() as conn:
        for row in rows:
            conn.execute(ANNOUNCEMENT_TEXTS_SQL, (*row, model))


def failed(item_ids: list[str]) -> set[str]:
    """The items among these whose answers were rejected TEXT_TRIES times: not asked for again."""
    if not item_ids:
        return set()
    with retrieval.connect() as conn:
        return {row["item_id"] for row in conn.execute(FAILED_SQL, (item_ids, TEXT_TRIES))}


def record_failure(item_ids: list[str]) -> None:
    """Count one more rejected answer for each of these items."""
    if item_ids:
        with retrieval.connect() as conn:
            conn.execute(FAILURE_SQL, (item_ids,))


def clean(text: str) -> str:
    """An answer's text as kept: no NUL (Postgres refuses it in text), no outer spaces."""
    return text.replace("\x00", "").strip()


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
          picks: bool = False, takeaways: bool = False) -> list[Card]:  # fmt: skip
    """The papers as cards, with their texts, the user's vote and whether they saved them.
    picks: they are the user's picks of the front page, so each says why. takeaways: with an
    announcement's takeaways (its page shows them; the front page doesn't)."""
    ids = [item.id for item in items]
    written = texts(ids)
    news = [i.id for i in items if i.kind == "announcement"]
    extra = announcement_texts(news) if takeaways else {}
    votes = accounts.get_votes(user.id, ids)
    saved = set(saved_ids(user.id, ids))
    topics = topics or {}
    result = []
    for item in items:
        headline, summary = written.get(item.id, (item.title, first_sentence(item.summary)))
        on = topics.get(item.id, [])
        result.append(Card(**item.model_dump(exclude={"summary", "vote", "source_name"}),
                           summary=summary, headline=headline, topics=on,
                           takeaways=extra.get(item.id, []),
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
    # An announcement is also pending while it has no takeaways (texts written as a paper's). An
    # item whose answers were rejected TEXT_TRIES times is not: it keeps its fallback.
    pending = []
    if llm.available("suggest", invites.PLATFORM):
        news = announcement_texts([c.id for c in shown if c.kind == "announcement"])
        pending = [c.id for c in shown if c.headline == c.title
                   or (c.kind == "announcement" and c.id not in news)]  # fmt: skip
        pending = [i for i in pending if i not in failed(pending)]
    if source:
        shown = [c for c in shown if c.source == source]
    if topic:
        shown = [c for c in shown if any(t.id == topic for t in c.topics)]
    return FrontPage(date=day, has_profile=profile is not None, relevant=shown, sources=sources,
                     topics=counts, texts_pending=pending)  # fmt: skip


# Gemini refused or is down (its errors, the network, the key): no answer, so nothing was paid and
# nothing is counted against the item.
GEMINI_ERRORS = (genai_errors.APIError, httpx.HTTPError, google.auth.exceptions.GoogleAuthError)
# An answer that can't be kept: malformed or cut JSON, an empty (blocked) answer, missing fields,
# or a text Postgres refuses. It was paid for, so it counts against the item (TEXT_TRIES).
REJECTED = (ValueError, KeyError, TypeError, AttributeError, psycopg.Error)


def write_texts(items: list[Item]) -> int:
    """Have Gemini write the missing texts of these items, charged to the platform, and keep them:
    one call for the papers' headlines and summaries, one per announcement (at most
    ANNOUNCEMENTS_PER_POST) for its headline, summary and takeaways, TEXT_CALLS at a time. Items
    whose answers were rejected TEXT_TRIES times are left out. Returns how many items were
    written; 0 without Gemini, once the platform's limit for the day is spent, or when the calls
    fail, so the page keeps its fallbacks."""
    todo = [i for i in items if i.id not in failed([i.id for i in items])]
    papers = [i for i in todo if i.kind != "announcement"]
    news = [i for i in todo if i.kind == "announcement"][:ANNOUNCEMENTS_PER_POST]
    calls = [lambda: write_papers(papers)] if papers else []
    calls += [lambda a=a: write_announcement(a) for a in news]
    with ThreadPoolExecutor(TEXT_CALLS) as pool:
        return sum(pool.map(lambda call: call(), calls))


def write_papers(papers: list[Item]) -> int:
    """Write these papers' headlines and summaries in one call, claimed just before it: how many
    were kept."""
    owner = uuid.uuid4()
    claimed = claim([i.id for i in papers], owner)
    try:
        # Read once the papers are claimed: a call that just ended kept its texts before it
        # released them, so they are seen here.
        written = texts(claimed)
        todo = [i for i in papers if i.id in claimed and i.id not in written]
        if not todo:
            return 0
        sent = [{"id": i.id, "title": i.title, "abstract": i.abstract} for i in todo]
        # A cap, so the credit held before the call is its most: 13 headlines and summaries,
        # thinking included, take far less.
        answer = llm.generate("suggest", json.dumps(sent, ensure_ascii=False),
                              system=TEXTS_PROMPT, schema=TEXTS_SCHEMA,
                              max_output_tokens=llm.RESERVE_OUTPUT,
                              user_id=invites.PLATFORM)  # fmt: skip
        wanted = {i.id for i in todo}
        try:
            rows = [(p["id"], clean(p["headline"]).rstrip("."), clean(p["summary"]))
                    for p in json.loads(answer)["papers"] if p["id"] in wanted]  # fmt: skip
            rows = [r for r in rows if 0 < len(r[1]) <= 200 and 0 < len(r[2]) <= 400]
            store_texts(rows, os.environ.get("SUGGEST_MODEL", ""))
        except REJECTED as error:
            log.warning("texts not kept for %d papers: %s", len(todo), type(error).__name__)
            rows = []
        record_failure(sorted(wanted - {r[0] for r in rows}))  # missing or out of bounds
        return len(rows)
    except llm.Unavailable:  # no key, or the platform's day is spent (llm.NotAllowed)
        return 0
    except GEMINI_ERRORS as error:
        log.warning("texts not written for %d papers: %s", len(papers), type(error).__name__)
        return 0
    finally:
        release(owner)


def write_announcement(item: Item) -> int:
    """Write an announcement's headline, summary and takeaways from its text, in one call,
    claimed just before it: 1 if they were kept. Nothing is asked for a text under
    ANNOUNCEMENT_MIN_CHARS."""
    text = body(item)
    if len(text) < ANNOUNCEMENT_MIN_CHARS:
        return 0
    owner = uuid.uuid4()
    if not claim([item.id], owner):
        return 0  # another call is writing it
    try:
        if item.id in announcement_texts([item.id]):
            return 0  # written meanwhile
        sent = {"source": item.source, "title": item.title, "text": text[:ANNOUNCEMENT_MAX_CHARS]}
        answer = llm.generate("suggest", json.dumps(sent, ensure_ascii=False),
                              system=ANNOUNCEMENT_PROMPT, schema=ANNOUNCEMENT_SCHEMA,
                              max_output_tokens=llm.RESERVE_OUTPUT,
                              user_id=invites.PLATFORM)  # fmt: skip
        try:
            out = json.loads(answer)
            headline, summary = clean(out["headline"]).rstrip("."), clean(out["summary"])
            points = [clean(p) for p in out["takeaways"] if clean(p)][:4]
            if not (0 < len(headline) <= 200 and 0 < len(summary) <= 400 and len(points) >= 3
                    and all(len(p) <= TAKEAWAY_CHARS for p in points)):  # fmt: skip
                raise ValueError("out of bounds")
            store_announcement_texts([(item.id, headline, summary, points)],
                                     os.environ.get("SUGGEST_MODEL", ""))  # fmt: skip
            return 1
        except REJECTED as error:
            log.warning("texts not kept for an announcement: %s", type(error).__name__)
            record_failure([item.id])
            return 0
    except llm.Unavailable:
        return 0
    except GEMINI_ERRORS as error:
        log.warning("texts not written for an announcement: %s", type(error).__name__)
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
    """Write the missing texts of these items (the ids GET /digest gave), if the front page can
    show them."""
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
