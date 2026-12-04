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
"""

import json
import os
import textwrap
from datetime import date
from pathlib import Path

import accounts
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
SELECT item_id, kind, source, url, title, abstract, published_at, details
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


def _by_votes(ids: list[str], user_id: str, vector: list[float]) -> list[str]:
    """The papers reordered by the profile's vector moved by the user's votes (ADR 0043), each
    scored by its best passage; unchanged if the user hasn't voted since their interests changed.
    Only the order changes: the papers are those that passed the cutoff on the profile alone, so
    votes can't make the front page show more or fewer, and MIN_SCORE keeps its meaning."""
    moved = accounts.with_votes(user_id, vector)
    if moved is None or len(ids) < 2:
        return ids
    with retrieval.connect() as conn:
        scores = {row["item_id"]: row["score"]
                  for row in conn.execute(VOTED_SQL, (str(moved), ids))}  # fmt: skip
    return sorted(ids, key=lambda i: -scores.get(i, -1.0))  # stable: ties keep the profile's order


def _live_search(query: str, limit: int, user_id: str) -> list[Item]:
    # A user's query is their profile (build_digest, the home): its vector is stored.
    vector = _profile_vector(user_id, query) if user_id else None
    # Chunks come best first, so the first chunk seen for a paper is its best one.
    best: dict[str, retrieval.Result] = {}
    for result in retrieval.search(query, CHUNKS, vector=vector):
        if result.score >= MIN_SCORE:
            best.setdefault(result.item_id, result)
    ids = _by_votes(list(best), user_id, vector) if user_id else list(best)
    ids = ids[:limit]

    # A paper whose day was reloaded since the search has no row any more: it is left out.
    rows = _paper_rows(ids)
    return [_with_reasons(_to_item(rows[i]), best[i].section_path, best[i].text)
            for i in ids if i in rows]  # fmt: skip


def day() -> str:
    """The date of the digest's papers: the latest indexed day (live), or today (mock)."""
    if _mode() == "mock":
        return date.today().isoformat()
    with retrieval.connect() as conn:
        latest = conn.execute("SELECT max(day) AS day FROM items").fetchone()["day"]
    return (latest or date.today()).isoformat()


def search(query: str, limit: int = 5, user_id: str = "") -> list[Item]:
    """Papers matching the query, best first ("Relevant to you"), for this user."""
    if _mode() == "live":
        return _live_search(query, limit, user_id)
    # The mock ignores the query and returns the example papers in order.
    relevant = [item for item in _mock_items() if item.section == "relevant"]
    return relevant[:limit]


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
