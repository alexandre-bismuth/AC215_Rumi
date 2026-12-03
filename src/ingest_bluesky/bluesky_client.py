"""The only code that calls Bluesky: its AppView's public API (api.bsky.app), with no account.

Without an account, a search gives one page of at most 100 posts: asking for the next page
(the cursor) is refused with a 403 on purpose. So we never page. We ask for the posts that name
our papers' arXiv ids, 30 ids a question (`2610.14405 | 2610.14397 | ...`, which Bluesky reads as
"any of these"; about 40 is too long a question), and split a question in two when it has more
than 100 answers.
"""

import hashlib
import json
import logging
import time
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from rumi_common.days import edition_window
from rumi_common.files import atomic

log = logging.getLogger("ingest_bluesky")

API = "https://api.bsky.app/xrpc"
PAGE_SIZE = 100  # the API's maximum
IDS_PER_QUERY = 30  # 30 ids make a question of about 390 characters; 40 (517) is refused
PROFILES_PER_CALL = 25  # app.bsky.actor.getProfiles' maximum
POSTS_PER_CALL = 25  # app.bsky.feed.getPosts' maximum
RETRIES = 4
MAX_WAIT = 60  # seconds: the longest Retry-After we honour


class Refused(RuntimeError):
    """Bluesky said no (403): anonymous search may have been closed. Raised before the run
    writes its items and links, so the posts already loaded stay."""


class BlueskyClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(
            headers={"User-Agent": "rumi-ac215 (Harvard AC215 course project)"},
            timeout=60,
            transport=transport,  # a fake one in tests
        )

    def get(self, method: str, params: dict | list) -> dict:
        """One API answer, retried a few times on a rate limit, a server error or a network
        failure (a timeout): waiting what Retry-After asks, else longer each time. A refusal
        (403) is not retried."""
        for attempt in range(1, RETRIES + 1):
            try:
                response = self.http.get(f"{API}/{method}", params=params)
            except httpx.TransportError as error:
                log.warning("Bluesky unreachable: %r (attempt %d)", error, attempt)
                time.sleep(5 * attempt)
                continue
            if response.status_code == 403:
                raise Refused(f"Bluesky refused {method} without an account (403)")
            if response.status_code not in (429, 500, 502, 503, 504):
                return response.raise_for_status().json()
            log.warning("Bluesky answered %d (attempt %d)", response.status_code, attempt)
            time.sleep(wait(response, attempt))
        raise RuntimeError(f"Bluesky failed {RETRIES} times")

    def close(self) -> None:
        self.http.close()


def wait(response: httpx.Response, attempt: int) -> float:
    """Seconds to wait before asking again: Retry-After when it gives seconds, at most MAX_WAIT."""
    try:
        return min(MAX_WAIT, max(0.0, float(response.headers["retry-after"])))
    except (KeyError, ValueError):
        return 5 * attempt


def saved_answer(client: BlueskyClient, method: str, params, raw: Path, refresh: bool) -> dict:
    """The API's answer to this question, from raw/ when it was asked before.

    Each answer is saved unchanged, with the question and the time it was asked: likes keep
    changing on the live site, so a re-run reads the same numbers, and the manifest's checksum
    pins down what was read. The file is named after the question.
    """
    key = hashlib.sha256(json.dumps([method, params]).encode()).hexdigest()[:16]
    page = raw / f"{method.rsplit('.', 1)[-1]}_{key}.json"
    if page.exists() and not refresh:
        return json.loads(page.read_text())
    saved = {
        "fetched_at": datetime.now(UTC).isoformat(),
        "method": method,
        "params": params,
        "answer": client.get(method, params),
    }
    with atomic(page) as tmp:
        tmp.write_text(json.dumps(saved))
    return saved


def posts_naming(
    client: BlueskyClient, arxiv_ids: list[str], day: date, raw: Path, refresh: bool = False
) -> list[dict]:
    """Every post of <day>'s edition (8:00 am Eastern the day before to 8:00 am on the day)
    that names one of these arXiv ids, in its text or its links. Each post gets `fetched_at`,
    the time its likes were read."""
    found: dict[str, dict] = {}
    for i in range(0, len(arxiv_ids), IDS_PER_QUERY):
        for post in _search(client, arxiv_ids[i : i + IDS_PER_QUERY], day, raw, refresh):
            found[post["uri"]] = post  # a post naming two ids comes back twice
    return list(found.values())


def _search(client, ids: list[str], day: date, raw: Path, refresh: bool) -> list[dict]:
    start, end = edition_window(day)
    params = {
        "q": " | ".join(ids),
        "sort": "top",  # if one id alone has over 100 posts, keep the most liked
        "since": start.isoformat().replace("+00:00", "Z"),
        "until": end.isoformat().replace("+00:00", "Z"),
        "limit": PAGE_SIZE,
    }
    saved = saved_answer(client, "app.bsky.feed.searchPosts", params, raw, refresh)
    posts = saved["answer"]["posts"]
    if saved["answer"].get("hitsTotal", 0) > len(posts):
        if len(ids) > 1:  # more than one page: ask each half instead
            half = len(ids) // 2
            return _search(client, ids[:half], day, raw, refresh) + _search(
                client, ids[half:], day, raw, refresh
            )
        log.warning("%s has over %d posts on %s: kept the most liked", ids[0], PAGE_SIZE, day)
    return [post | {"fetched_at": saved["fetched_at"]} for post in posts]


def profiles(client: BlueskyClient, dids: list[str], raw: Path, refresh=False) -> dict[str, dict]:
    """The public profiles of these accounts (posts, age, description), by DID."""
    found = {}
    for i in range(0, len(dids), PROFILES_PER_CALL):
        params = [("actors", did) for did in dids[i : i + PROFILES_PER_CALL]]
        saved = saved_answer(client, "app.bsky.actor.getProfiles", params, raw, refresh)
        found |= {profile["did"]: profile for profile in saved["answer"]["profiles"]}
    return found


def current_posts(client: BlueskyClient, uris: list[str], raw: Path, refresh=False) -> dict:
    """The posts at these addresses as Bluesky shows them now, by address. A post deleted, or
    hidden from logged-out readers, is missing from the answer. An answer naming a post that
    wasn't asked is not trusted: nothing is returned for any (RuntimeError)."""
    found = {}
    for i in range(0, len(uris), POSTS_PER_CALL):
        asked = uris[i : i + POSTS_PER_CALL]
        params = [("uris", uri) for uri in asked]
        saved = saved_answer(client, "app.bsky.feed.getPosts", params, raw, refresh)
        posts = saved["answer"]["posts"]  # no "posts": a broken answer, KeyError
        if not {post["uri"] for post in posts} <= set(asked):
            raise RuntimeError("Bluesky answered with posts that were not asked")
        found |= {post["uri"]: post | {"fetched_at": saved["fetched_at"]} for post in posts}
    return found
