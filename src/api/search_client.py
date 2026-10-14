"""How the app routes get papers from retrieval's /search.

Two modes, chosen by the SEARCH_MODE environment variable:
- "mock" (default): return the example papers in mock_items.json, so the app
  works before the real /search exists.
- "http": call the real /search at SEARCH_URL.
Switching is a config change, not a code change.
"""

import json
import os
from pathlib import Path

import httpx
from models import Item

MOCK_FILE = Path(__file__).parent / "mock_items.json"


def _mock_items() -> list[Item]:
    """All example papers from the mock file."""
    rows = json.loads(MOCK_FILE.read_text())
    return [Item(**row) for row in rows]


def search(query: str, limit: int = 5) -> list[Item]:
    """Papers matching the query, best first ("Relevant to you")."""
    mode = os.environ.get("SEARCH_MODE", "mock")

    if mode == "mock":
        # The mock ignores the query and returns the example papers in order.
        relevant = [item for item in _mock_items() if item.section == "relevant"]
        return relevant[:limit]

    if mode == "http":
        # The real /search is built by Retrieval. Its exact request and
        # response format still has to be agreed; this assumes
        # GET /search?q=...&limit=... returning a JSON list of items.
        url = os.environ.get("SEARCH_URL", "http://localhost:9000")
        response = httpx.get(f"{url}/search", params={"q": query, "limit": limit}, timeout=10)
        response.raise_for_status()
        return [Item(**row) for row in response.json()]

    raise ValueError(f"Unknown SEARCH_MODE: {mode!r} (use 'mock' or 'http')")


def must_see(limit: int = 5) -> list[Item]:
    """The field's headlines ("Must see"). Mock data until MS4."""
    headlines = [item for item in _mock_items() if item.section == "must_see"]
    return headlines[:limit]


def get_item(item_id: str) -> Item | None:
    """One paper by id, or None if it doesn't exist. Mock data for now."""
    for item in _mock_items():
        if item.id == item_id:
            return item
    return None
