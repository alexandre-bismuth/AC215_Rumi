"""The topic catalog and the topics each user follows.

The catalog (research areas, arXiv categories, labs and companies) is written in
topic_catalog.json and copied into the topics table at every start: a changed name or alias lands
on the next deploy. Topics are never deleted, since users follow them and papers are tagged with
them (item_topics, the home's lane).

The routes are in onboarding.py; this file only reads and writes the tables.
"""

import json
from pathlib import Path

from pydantic import BaseModel

CATALOG_FILE = Path(__file__).parent / "topic_catalog.json"
KINDS = ("area", "category", "lab")

# A topic's followers count toward "Hottest" only once this many users follow it. Below that its
# place comes from the catalog's own order ("hot" in the JSON): with few users, the list would
# otherwise show one person's choices to everyone.
MIN_FOLLOWERS = 3
SECTION_SIZE = 8  # topics per section of step 2
SEARCH_LIMIT = 8

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics (
    topic_id   text PRIMARY KEY,                 -- "retrieval-and-embeddings", "cs.CL", "anthropic"
    name       text NOT NULL,                    -- "Retrieval and embeddings"
    kind       text NOT NULL CHECK (kind IN ('area', 'category', 'lab')),
    aliases    text[] NOT NULL DEFAULT '{}',     -- other names, for search and matching: {"RAG"}
    categories text[] NOT NULL DEFAULT '{}',     -- arXiv categories its papers appear in
    related    text[] NOT NULL DEFAULT '{}',     -- nearby topics, closest first
    hot_rank   integer                           -- the catalog's order for "Hottest"; null: not in it
);

CREATE TABLE IF NOT EXISTS user_topics (
    user_id     text NOT NULL REFERENCES users ON DELETE CASCADE,
    topic_id    text NOT NULL REFERENCES topics,
    followed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, topic_id)
);
"""

UPSERT = """
INSERT INTO topics (topic_id, name, kind, aliases, categories, related, hot_rank)
VALUES (%(id)s, %(name)s, %(kind)s, %(aliases)s, %(categories)s, %(related)s, %(hot)s)
ON CONFLICT (topic_id) DO UPDATE
SET name = excluded.name, kind = excluded.kind, aliases = excluded.aliases,
    categories = excluded.categories, related = excluded.related, hot_rank = excluded.hot_rank
"""


class Topic(BaseModel):
    """A topic as the screens show it."""

    id: str
    name: str
    kind: str  # "area", "category" (an arXiv category; the id is its code) or "lab"


def load_catalog() -> list[dict]:
    """The catalog file's topics, with every field filled in.

    An arXiv category's nearby topics are the areas found in it, so the file doesn't repeat them.
    """
    topics = json.loads(CATALOG_FILE.read_text())
    for topic in topics:
        for field in ("aliases", "categories", "related"):
            topic.setdefault(field, [])
        topic.setdefault("hot", None)
    areas = sorted((t for t in topics if t["kind"] == "area"), key=lambda t: t["hot"] or 1000)
    for topic in topics:
        if topic["kind"] == "category" and not topic["related"]:
            topic["related"] = [a["id"] for a in areas if topic["id"] in a["categories"]]
    return topics


CATALOG = load_catalog()  # read once; also used to check the topics Gemini suggests


def create_tables(conn) -> None:
    """Create the tables if they don't exist, then copy the catalog in."""
    conn.execute(SCHEMA)
    with conn.cursor() as cur:
        cur.executemany(UPSERT, CATALOG)


def delete_rows(conn, user_id: str) -> None:
    """Remove everything this file stores about the user, in the caller's transaction
    (onboarding.delete_user, the one DELETE /me calls)."""
    conn.execute("DELETE FROM user_topics WHERE user_id = %s", (user_id,))


def all_topics(conn, user_id: str) -> list[dict]:
    """Every topic, with whether the user follows it, areas first, each kind in catalog order."""
    return conn.execute(
        """
        SELECT t.topic_id AS id, t.name, t.kind, u.user_id IS NOT NULL AS followed
        FROM topics t LEFT JOIN user_topics u ON u.topic_id = t.topic_id AND u.user_id = %s
        ORDER BY array_position(%s, t.kind), t.hot_rank NULLS LAST, t.name
        """,
        (user_id, list(KINDS)),
    ).fetchall()


def followed(conn, user_id: str) -> list[Topic]:
    """The topics the user follows, in the order they chose them."""
    rows = conn.execute(
        """
        SELECT t.topic_id AS id, t.name, t.kind FROM user_topics u JOIN topics t USING (topic_id)
        WHERE u.user_id = %s ORDER BY u.followed_at, t.name
        """,
        (user_id,),
    ).fetchall()
    return [Topic(**row) for row in rows]


def known(conn, topic_ids: list[str]) -> set[str]:
    """Which of these ids are in the catalog."""
    rows = conn.execute("SELECT topic_id FROM topics WHERE topic_id = ANY(%s)", (topic_ids,))
    return {row["topic_id"] for row in rows}


def follow(conn, user_id: str, topic_id: str) -> None:
    # clock_timestamp(), not now() (the transaction's start): topics followed together keep
    # their order.
    conn.execute(
        "INSERT INTO user_topics (user_id, topic_id, followed_at) VALUES (%s, %s, clock_timestamp())"
        " ON CONFLICT DO NOTHING",
        (user_id, topic_id),
    )


def unfollow(conn, user_id: str, topic_id: str) -> None:
    conn.execute(
        "DELETE FROM user_topics WHERE user_id = %s AND topic_id = %s", (user_id, topic_id)
    )


def set_followed(conn, user_id: str, topic_ids: list[str]) -> None:
    """Follow exactly these topics. Those already followed keep their date."""
    conn.execute(
        "DELETE FROM user_topics WHERE user_id = %s AND NOT topic_id = ANY(%s)",
        (user_id, topic_ids),
    )
    for topic_id in topic_ids:  # in the order given, so the profile text keeps it
        follow(conn, user_id, topic_id)


def search(conn, query: str) -> list[Topic]:
    """Topics whose name, id or an alias contains the query. An exact id or name comes first, then
    names that start with it, then names with a word that does; areas and labs before arXiv
    categories."""
    text = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = conn.execute(
        """
        SELECT topic_id AS id, name, kind FROM topics
        WHERE name ILIKE %(any)s OR topic_id ILIKE %(any)s
           OR EXISTS (SELECT FROM unnest(aliases) AS alias WHERE alias ILIKE %(any)s)
        ORDER BY lower(%(exact)s) IN (lower(topic_id), lower(name)) DESC, name ILIKE %(start)s DESC, name ILIKE %(word)s DESC, kind = 'category',
                 hot_rank NULLS LAST, name
        LIMIT %(limit)s
        """,
        {
            "any": f"%{text}%",
            "start": f"{text}%",
            "word": f"% {text}%",
            "exact": query,
            "limit": SEARCH_LIMIT,
        },
    ).fetchall()
    return [Topic(**row) for row in rows]


class Picks(BaseModel):
    """Step 2's sections, in page order. No topic is in two sections."""

    from_work: list[Topic]  # suggested from the user's description and sources
    hottest: list[Topic]  # most followed on Rumi (no counts), else the catalog's order
    labs: list[Topic]  # labs and companies: suggested ones first
    nearby: list[Topic]  # close to the suggested and followed topics
    others: list[Topic]  # followed topics that no section above shows
    selected: list[str]  # ids selected when the page opens: the followed, else the top suggestions


def picks(conn, user_id: str, suggested: list[str], select_labs: bool = True) -> Picks:
    """Step 2's sections for this user, from the topics suggested for them (best first).
    select_labs: whether suggested labs are selected when the page opens, as the top suggestions
    are."""
    rows = conn.execute("SELECT topic_id, name, kind, related, hot_rank FROM topics").fetchall()
    catalog = {row["topic_id"]: row for row in rows}
    counts = conn.execute(
        "SELECT topic_id, count(*) AS n FROM user_topics GROUP BY topic_id HAVING count(*) >= %s",
        (MIN_FOLLOWERS,),
    ).fetchall()
    followers = {row["topic_id"]: row["n"] for row in counts}
    mine = [topic.id for topic in followed(conn, user_id)]

    def topic(topic_id: str) -> Topic:
        row = catalog[topic_id]
        return Topic(id=topic_id, name=row["name"], kind=row["kind"])

    def by_popularity(ids) -> list[str]:
        """Most followers first (counted from MIN_FOLLOWERS), then the catalog's order."""
        return sorted(ids, key=lambda i: (-followers.get(i, 0), catalog[i]["hot_rank"] or 1000))

    suggested = [i for i in dict.fromkeys(suggested) if i in catalog]
    from_work = [i for i in suggested if catalog[i]["kind"] != "lab"][:SECTION_SIZE]
    work_labs = [i for i in suggested if catalog[i]["kind"] == "lab"]
    shown = set(from_work)

    # Nearby: the topics most often related to the suggested and followed ones.
    near: dict[str, int] = {}
    for seed in from_work + mine:
        for i in catalog[seed]["related"]:
            if i in catalog and catalog[i]["kind"] != "lab" and i not in shown and i not in mine:
                near[i] = near.get(i, 0) + 1
    nearby = sorted(near, key=lambda i: -near[i])[:SECTION_SIZE]  # stable: closest first on ties
    shown |= set(nearby)

    candidates = [
        i
        for i, row in catalog.items()
        if row["kind"] != "lab" and (i in followers or row["hot_rank"] is not None)
    ]
    hottest = [i for i in by_popularity(candidates) if i not in shown and i not in mine]
    hottest = hottest[:SECTION_SIZE]
    shown |= set(hottest)

    hot_labs = [
        i
        for i, row in catalog.items()
        if row["kind"] == "lab" and (i in followers or row["hot_rank"] is not None)
    ]
    labs = list(dict.fromkeys(work_labs + by_popularity(hot_labs)))[:SECTION_SIZE]
    shown |= set(labs)

    selected = mine or from_work[:3] + (work_labs[:2] if select_labs else [])
    return Picks(
        from_work=[topic(i) for i in from_work],
        hottest=[topic(i) for i in hottest],
        labs=[topic(i) for i in labs],
        nearby=[topic(i) for i in nearby],
        others=[topic(i) for i in mine if i not in shown],
        selected=selected,
    )
