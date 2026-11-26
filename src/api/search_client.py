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
"""

import json
import os
import textwrap
from datetime import date
from pathlib import Path

import search as retrieval
from models import Figure, Item

MOCK_FILE = Path(__file__).parent / "mock_items.json"

# Chunks asked from search.search() per digest: its maximum, since several chunks of the same
# paper often fill the top ranks and we need enough distinct papers.
CHUNKS = retrieval.CANDIDATES

# A paper whose best passage scores below this isn't shown: the digest would otherwise always fill
# its 5 places, however far the papers are from the profile. 0.60 because unrelated papers score
# up to ~0.67 and related ones down to ~0.55 on full text: on 8 test profiles (11/12), it raised
# the share of related papers in the top 5 from 0.46 to 0.67, and the top 5 lost 1 related of 17.
MIN_SCORE = 0.60

ITEMS_SQL = """
SELECT item_id, title, abstract, published_at, details
FROM items
WHERE item_id = ANY(%s)
"""

# The paper page shows 1 to 3 figures: the first ones by number, since Figure 1 is often the
# paper's overview. Every row of the figures table has an image URL.
MAX_FIGURES = 3
FIGURES_SQL = """
SELECT item_id, caption, url
FROM figures
WHERE item_id = ANY(%s)
ORDER BY item_id, number
"""

# Each user's reasons from their last live search, by user id then paper id, so the detail page
# can show its closest passage without searching again. Paper text only, never the query. A new
# search replaces the user's reasons, so each user keeps one digest's worth.
_reasons: dict[str, dict[str, tuple[str, str]]] = {}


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
    """The items table's rows for these papers, by id, each with its first figures."""
    with retrieval.connect() as conn:
        papers = conn.execute(ITEMS_SQL, (item_ids,))
        rows = {row["item_id"]: row | {"figures": []} for row in papers}
        # index creates the figures table; a database loaded from the example day has none yet.
        if conn.execute("SELECT to_regclass('figures') AS name").fetchone()["name"]:
            for figure in conn.execute(FIGURES_SQL, (item_ids,)):
                shown = rows[figure["item_id"]]["figures"]
                if len(shown) < MAX_FIGURES:
                    shown.append(Figure(url=figure["url"], caption=figure["caption"]))
    return rows


def _to_item(row: dict) -> Item:
    """An app Item from an items row and its figures (no reasons: those depend on the search)."""
    details = row["details"] or {}
    abstract = " ".join(row["abstract"].split())  # arXiv abstracts keep their line breaks
    return Item(
        id=row["item_id"],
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


def _reasons_for(result: retrieval.Result) -> tuple[str, str]:
    """Placeholder reasons from the best chunk: where it is in the paper, and what it says."""
    where = " > ".join(result.section_path) or "the title block"
    excerpt = textwrap.shorten(" ".join(result.text.split()), 400, placeholder=" ...")
    return f"Closest passage: {where}", f"From {where}: “{excerpt}”"


def _live_search(query: str, limit: int, user_id: str) -> list[Item]:
    # Chunks come best first, so the first chunk seen for a paper is its best one.
    best: dict[str, retrieval.Result] = {}
    for result in retrieval.search(query, CHUNKS):
        if result.score >= MIN_SCORE:
            best.setdefault(result.item_id, result)
    ids = list(best)[:limit]

    rows = _paper_rows(ids)
    items = []
    _reasons[user_id] = {}
    for item_id in ids:
        reason_short, reason_long = _reasons_for(best[item_id])
        _reasons[user_id][item_id] = (reason_short, reason_long)
        item = _to_item(rows[item_id])
        items.append(item.model_copy(update={"reason_short": reason_short,
                                             "reason_long": reason_long}))  # fmt: skip
    return items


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
    """One paper by id, with the reasons of this user's last search, or None if it doesn't exist."""
    if _mode() == "mock":
        return next((item for item in _mock_items() if item.id == item_id), None)

    # "Must see" stays mock in live mode too, so its papers come from the mock file.
    headline = next((item for item in must_see(limit=100) if item.id == item_id), None)
    if headline:
        return headline
    row = _paper_rows([item_id]).get(item_id)
    if row is None:
        return None
    reason_short, reason_long = _reasons.get(user_id, {}).get(item_id, (None, None))
    return _to_item(row).model_copy(update={"reason_short": reason_short,
                                            "reason_long": reason_long})  # fmt: skip
