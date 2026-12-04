"""Where the app routes get papers from.

Two modes, chosen by the SEARCH_MODE environment variable:
- "mock" (default): the example papers in mock_items.json, so the papers need no index or GCP
  credentials (profiles and votes still need the database: accounts.py).
- "live": Retrieval's search (search.py), called in-process rather than over HTTP: no hop to
  ourselves, no HTTP timeout against embed's ~45 s cold start, and no query text in the
  access log. It needs the database and the embed service (see README).
Switching is a config change, not a code change.

search.search() returns chunks; the digest shows papers. So live mode groups the chunks by
paper, keeps each paper's best chunk, and reads the paper's abstract and category from the
items table, plus its first figures from the figures table. For now, the summary and description
are the start of the abstract, and the reasons quote the passage closest to the profile.

A user's profile is embedded once: its vector is stored with it (accounts.py) and reused until the
text or the model changes, so the front page doesn't wake the GPU every time.

A user's 👍/👎 reorder the papers that pass the cutoff (ADR 0043): they never change how many show.

The front page (front()) covers the last 4 editions (ranking.py): it searches today's and newer
ones, adds the older ones' items that are hot enough, and orders them by relevance and hot. The
email (since()) searches every edition since the reader's last email, and orders them the same way.
"""

import json
import os
import textwrap
from datetime import date, datetime
from pathlib import Path

import accounts
import ranking
import search as retrieval
from models import Figure, Item

MOCK_FILE = Path(__file__).parent / "mock_items.json"

# Chunks asked from search.search() per digest: its maximum, since several chunks of the same
# paper often fill the top ranks and we need enough distinct papers.
CHUNKS = retrieval.CANDIDATES

# A paper whose best passage scores below this isn't shown: the front page would otherwise always
# fill its places, however far the papers are from the profile. First 0.60, measured on short
# descriptions (11/12, ADR 0035). The profile text now also holds the topics and a summary of the
# sources (ADR 0051), which scores lower: on the example day a retrieval profile had 3 papers at
# 0.60 and 9 at 0.55, all related, while an unrelated biology profile had 1 paper at 0.55 (11/26).
MIN_SCORE = 0.55

# Only the kinds the app shows (models.Item): another kind is a post, which points to an item, and
# one such row must not fail a whole page.
ITEMS_SQL = """
SELECT item_id, kind, source, url, title, abstract, published_at, details, day
FROM items
WHERE item_id = ANY(%s) AND kind IN ('paper', 'announcement')
"""

# A paper shows 1 to 3 figures (the front page its first): the first ones by number, since
# Figure 1 is often the paper's overview. Every row of the figures table has an image URL.
MAX_FIGURES = 3
FIGURES_SQL = """
SELECT item_id, caption, url
FROM figures
WHERE item_id = ANY(%s)
ORDER BY item_id, number
"""

# Each paper's best passage for a vector: for the papers a user's votes reorder.
VOTED_SQL = """
SELECT item_id, max(1 - (embedding <=> %s::halfvec))::float AS score
FROM chunks
WHERE item_id = ANY(%s)
GROUP BY item_id
"""

# The paper's passage closest to the user's stored profile vector, for the detail page's reasons:
# the passage the front page quoted, without searching again. None once its passages are gone.
CLOSEST_SQL = f"""
SELECT c.section_path, c.text, (1 - (c.embedding <=> p.embedding))::float AS score
FROM chunks c JOIN profiles p ON p.user_id = %s AND p.embedding_model = %s
WHERE c.item_id = %s AND c.item_id NOT IN ({retrieval.PRUNED})
ORDER BY c.embedding <=> p.embedding
LIMIT 1
"""


def _mode() -> str:
    mode = os.environ.get("SEARCH_MODE", "mock")
    if mode not in ("mock", "live"):
        raise ValueError(f"Unknown SEARCH_MODE: {mode!r} (use 'mock' or 'live')")
    return mode


def _mock_items() -> list[Item]:
    """All example papers from the mock file."""
    rows = json.loads(MOCK_FILE.read_text())
    return [Item(**row) for row in rows]


def _paper_rows(item_ids: list[str]) -> dict[str, dict]:
    """The items table's rows for these items, by id, each with its first figures. An id without a
    row, or whose row is of another kind, is left out."""
    with retrieval.connect() as conn:
        papers = conn.execute(ITEMS_SQL, (item_ids,))
        rows = {row["item_id"]: row | {"figures": []} for row in papers}
        # index creates the figures table; a database loaded from the example day has none yet.
        if conn.execute("SELECT to_regclass('figures') AS name").fetchone()["name"]:
            for figure in conn.execute(FIGURES_SQL, (list(rows),)):
                shown = rows[figure["item_id"]]["figures"]
                if len(shown) < MAX_FIGURES:
                    shown.append(Figure(url=figure["url"], caption=figure["caption"]))
    return rows


def _to_item(row: dict) -> Item:
    """An app Item from an items row and its figures (no reasons: those depend on the search).
    An announcement's details are empty: no category, no authors."""
    details = row["details"] or {}
    abstract = " ".join(row["abstract"].split())  # arXiv abstracts keep their line breaks
    return Item(
        id=row["item_id"],
        kind=row["kind"],
        source=row["source"],
        url=row["url"],
        section="relevant",
        category=details.get("primary_category", ""),
        title=row["title"],
        authors=details.get("authors", []),
        summary=textwrap.shorten(abstract, 220, placeholder=" ..."),
        description=textwrap.shorten(abstract, 600, placeholder=" ..."),
        abstract=abstract,
        submitted_date=row["published_at"].date().isoformat(),
        day=row["day"].isoformat(),
        figures=row["figures"],
    )


def _with_reasons(item: Item, section_path: list[str], text: str) -> Item:
    """The item with placeholder reasons from its best chunk: where it is, and what it says."""
    where = " > ".join(section_path) or "the title block"
    excerpt = textwrap.shorten(" ".join(text.split()), 400, placeholder=" ...")
    return item.model_copy(update={"reason_short": f"Closest passage: {where}",
                                   "reason_long": f"From {where}: “{excerpt}”"})  # fmt: skip


def _profile_vector(user_id: str, interests: str) -> list[float]:
    """The profile's stored vector, or, if its text or the model changed, a new one, stored."""
    vector = accounts.stored_vector(user_id, interests)
    if vector is None:
        vector = retrieval.embed_profile(interests)
        accounts.store_vector(user_id, interests, vector)
    return vector


def _vote_scores(ids: list[str], user_id: str, vector: list[float]) -> dict[str, float] | None:
    """Each paper's best passage for the profile's vector moved by the user's votes (ADR 0043);
    None if the user hasn't voted since their interests changed. They replace the profile's scores
    in the order only: the papers are those that passed the cutoff on the profile alone, so votes
    can't make the front page show more or fewer, and MIN_SCORE keeps its meaning."""
    moved = accounts.with_votes(user_id, vector)
    if moved is None or len(ids) < 2:
        return None
    with retrieval.connect() as conn:
        return {row["item_id"]: row["score"]
                for row in conn.execute(VOTED_SQL, (str(moved), ids))}  # fmt: skip


def _days() -> ranking.Days:
    """Today, the newest edition and the window's days (ranking.py); today alone in mock mode,
    whose papers have no day."""
    if _mode() == "mock":
        return ranking.Days(date.today(), date.today(), [])
    with retrieval.connect() as conn:
        return ranking.days(conn)


def _window_hot() -> tuple[ranking.Days, dict[str, tuple[date, float]]]:
    """The front page's days and the hot scores of the window's items (ranking.window_hot)."""
    with retrieval.connect() as conn:
        return ranking.window_hot(conn)


# Each item's passage closest to a vector, with its similarity.
BEST_PASSAGE_SQL = """
SELECT DISTINCT ON (item_id) item_id, section_path, text,
       (1 - (embedding <=> %(vector)s::halfvec))::float AS score
FROM chunks
WHERE item_id = ANY(%(ids)s)
ORDER BY item_id, embedding <=> %(vector)s::halfvec
"""


def _best_passages(ids: list[str], vector: list[float]) -> dict[str, tuple[float, list[str], str]]:
    """Each item's passage closest to the vector: (similarity, section path, text), by id."""
    if not ids:
        return {}
    with retrieval.connect() as conn:
        rows = conn.execute(BEST_PASSAGE_SQL, {"ids": ids, "vector": str(vector)})
        return {r["item_id"]: (r["score"], r["section_path"], r["text"]) for r in rows}


# The items among these that the user voted on or saved before a time (NULL: ever). The front
# page's time is when its newest edition ended (ranking.edition_end): what they did before was on
# an earlier front page; what they act on today stays, so the page doesn't change while it is read.
DEALT_WITH_SQL = """
SELECT item_id FROM saved
WHERE user_id = %(user)s AND item_id = ANY(%(ids)s)
  AND saved_at < coalesce(%(before)s::timestamptz, 'infinity')
UNION
SELECT item_id FROM feedback
WHERE user_id = %(user)s AND item_id = ANY(%(ids)s)
  AND voted_at < coalesce(%(before)s::timestamptz, 'infinity')
"""


def _dealt_with(user_id: str, ids: list[str], before: datetime | None) -> set[str]:
    """What the user saved or voted on before a time, or ever (None)."""
    if not (user_id and ids):
        return set()
    params = {"user": user_id, "ids": ids, "before": before}
    with retrieval.connect() as conn:
        return {row["item_id"] for row in conn.execute(DEALT_WITH_SQL, params)}


def _search(query: str, vector: list[float], days: list[date]) -> dict[str, tuple]:
    """Each item's best passage in these editions, if it reaches MIN_SCORE: (similarity, section
    path, text), by id. One search per edition, so no day's papers crowd out another's. Chunks
    come best first, so the first chunk seen for a paper is its best one."""
    best: dict[str, tuple[float, list[str], str]] = {}
    for day in days:
        for r in retrieval.search(query, CHUNKS, day=day, vector=vector):
            if r.score >= MIN_SCORE:
                best.setdefault(r.item_id, (r.score, r.section_path, r.text))
    return best


def _picks(best: dict[str, tuple], user_id: str, vector: list[float], hot: dict[str, float],
           today: date | None, before: datetime | None, limit: int) -> list[Item]:  # fmt: skip
    """These items in the front page's order (ranking.order), by relevance moved by the user's
    votes, without what they dealt with before `before` (None: ever)."""
    ids = list(best)
    relevance = {i: p[0] for i, p in best.items()}
    relevance |= (_vote_scores(ids, user_id, vector) if user_id else None) or {}
    # A paper whose day was reloaded since the search has no row any more: it is left out.
    rows = _paper_rows(ids)
    ids = sorted((i for i in ids if i in rows), key=lambda i: -relevance[i])
    candidates = [(i, rows[i]["day"], relevance[i]) for i in ids]
    picks = ranking.order(candidates, hot, today, _dealt_with(user_id, ids, before))[:limit]
    return [_with_reasons(_to_item(rows[i]), best[i][1], best[i][2]) for i in picks]


def _live_front(query: str, user_id: str, limit: int):
    window, hot_items = _window_hot()
    # A user's query is their profile (the home): its vector is stored.
    vector = _profile_vector(user_id, query) if user_id else retrieval.embed_profile(query)
    # Today's and newer editions are searched.
    best = _search(query, vector, [d for d in window.window
                                   if not window.today or d >= window.today])  # fmt: skip
    # Older editions: only items hot enough stay (ranking.order), a handful, so each is compared
    # with the profile directly: a search of their day could miss them behind closer papers.
    older = [i for i, (day, h) in hot_items.items()
             if window.today and day < window.today and h >= ranking.HOT_MIN]  # fmt: skip
    for i, passage in _best_passages(older, vector).items():
        if passage[0] >= MIN_SCORE:
            best.setdefault(i, passage)
    hot = {i: h for i, (_, h) in hot_items.items()}
    ended = ranking.edition_end(window.newest) if window.newest else None
    return window, _picks(best, user_id, vector, hot, window.today, ended, limit)


# The editions an email covers: those after the newest one the reader's last email covered, up to
# `through`, 8 days at most: a Monday that failed all day still fits (Friday's before the load to the
# next Friday's after it), a reader back after weeks gets 8 days, and a run stays short.
# A first email gets those that keep all their passages (index's view passages_since: the newest
# 4 with papers, and those without papers between and after them). An older edition keeps one
# passage per item, its abstract (index --prune): its items are searched and ranked on that.
EDITIONS_SQL = """
SELECT DISTINCT day FROM items
WHERE day > coalesce(%(after)s::date, (SELECT day - 1 FROM passages_since), '-infinity')
  AND day > %(through)s::date - 8 AND day <= %(through)s
ORDER BY day
"""
# The editions the reader's next email would cover now: after their last one's, up to the newest
# loaded, which weekly_email.py's claim takes as the email's own.
UNSENT_SQL = """
SELECT (SELECT last_email_edition FROM profiles WHERE user_id = %s) AS after, max(day) AS through
FROM items
"""


def unsent(user_id: str) -> tuple[date | None, date | None]:
    """The editions (after, through] the user's next email would cover now; mock mode has none."""
    if _mode() == "mock":
        return None, None
    with retrieval.connect() as conn:
        row = conn.execute(UNSENT_SQL, (user_id,)).fetchone()
    return row["after"], row["through"]


def since(query: str, user_id: str, after: date | None, through: date | None,
          limit: int) -> list[Item]:  # fmt: skip
    """The email's items: the user's picks of the editions after `after` up to `through`, ranked
    as the front page ranks today's, with no edition ahead for being newer: each is searched, and
    hot is not decayed (ranking.hot at age 0). None if no edition is new. The example papers in
    mock mode."""
    if _mode() == "mock":
        return front(query, user_id, limit)[1]
    with retrieval.connect() as conn:
        days = [r["day"] for r in conn.execute(EDITIONS_SQL, {"after": after, "through": through})]
    if not days:
        return []
    vector = _profile_vector(user_id, query)
    best = _search(query, vector, days)
    with retrieval.connect() as conn:
        hot = {i: ranking.hot(s, 0) for i, s in ranking.signals(conn, list(best)).items()}
    # Every edition counts as today (days[0]): none needs ranking.HOT_MIN to stay. What the reader
    # saved or voted on, whenever, is left out (None).
    return _picks(best, user_id, vector, hot, days[0], None, limit)


def front(query: str, user_id: str = "", limit: int = 13) -> tuple[ranking.Days, list[Item]]:
    """The front page for this profile and user: its days, and its items best first."""
    if _mode() == "live":
        return _live_front(query, user_id, limit)
    # The mock ignores the query and returns the example papers in order.
    relevant = [item for item in _mock_items() if item.section == "relevant"]
    return _days(), relevant[:limit]


def day() -> str:
    """Today (ranking.py): the newest edition that has papers (live), or today's date (mock)."""
    return (_days().today or date.today()).isoformat()


def search(query: str, limit: int = 5, user_id: str = "") -> list[Item]:
    """The front page's items for the query, best first ("Relevant to you"), for this user."""
    return front(query, user_id, limit)[1]


def must_see(limit: int = 5) -> list[Item]:
    """The field's headlines ("Must see"). The example papers in both modes for now."""
    headlines = [item for item in _mock_items() if item.section == "must_see"]
    return headlines[:limit]


def get_item(item_id: str, user_id: str = "") -> Item | None:
    """One paper by id, with its reasons for this user, or None if it doesn't exist."""
    if _mode() == "mock":
        return next((item for item in _mock_items() if item.id == item_id), None)

    # "Must see" stays mock in live mode too, so its papers come from the mock file.
    headline = next((item for item in must_see(limit=100) if item.id == item_id), None)
    if headline:
        return headline
    row = _paper_rows([item_id]).get(item_id)
    if row is None:
        return None
    with retrieval.connect() as conn:
        closest = conn.execute(CLOSEST_SQL, (user_id, retrieval.EMBED_MODEL, item_id)).fetchone()
    # Reasons only where the front page would have shown the paper: close enough to the profile.
    if closest and closest["score"] >= MIN_SCORE:
        return _with_reasons(_to_item(row), closest["section_path"], closest["text"])
    return _to_item(row)


def get_items(item_ids: list[str]) -> list[Item]:
    """Several papers by id, in that order, leaving out those that don't exist (Saved, search)."""
    if _mode() == "mock":
        found = {item.id: item for item in _mock_items()}
    else:
        found = {item.id: item for item in must_see(limit=100)}  # mock in both modes, as above
        found |= {i: _to_item(row) for i, row in _paper_rows(item_ids).items()}
    return [found[i] for i in item_ids if i in found]
