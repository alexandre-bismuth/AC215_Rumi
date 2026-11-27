"""Notion, through Rumi's public integration (connect.py has the flow): the text of the pages the
user picks on Notion's own consent screen. The integration only asks to read content, and its
token only sees the pages picked (and the pages inside them).
"""

import logging
import time
from urllib.parse import urlencode

import httpx
from connectors import MAX_TEXT, NothingPicked, Read, SourceError, clean, plural

log = logging.getLogger("connect")

API = "https://api.notion.com/v1"
VERSION = "2026-03-11"  # the Notion-Version header: the API's answers' shape
PAGES = 25  # pages read, the most recently edited first
DEPTH = 3  # levels of nested blocks read (lists in toggles in callouts)
REQUESTS = 80  # at most, for one import: Notion allows ~3 a second
DEADLINE = 30  # seconds of reading; past it, what was read is kept


def authorize_url(settings: dict, redirect_uri: str, state: str) -> str:
    query = {
        "client_id": settings["client_id"],
        "response_type": "code",
        "owner": "user",
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"{API}/oauth/authorize?{urlencode(query)}"


def post(http: httpx.Client, settings: dict, path: str, body: dict) -> httpx.Response:
    """A call made as the integration itself (Basic auth): the token exchange, the revoke."""
    return http.post(
        f"{API}{path}",
        json=body,
        headers={"Notion-Version": VERSION},
        auth=(settings["client_id"], settings["client_secret"]),
    )


def exchange(http: httpx.Client, settings: dict, code: str, redirect_uri: str) -> dict:
    response = post(
        http,
        settings,
        "/oauth/token",
        {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri},
    ).raise_for_status()
    body = response.json()
    return {
        "token": body["access_token"],
        "workspace": body.get("workspace_name") or "Notion",
        "workspace_id": body["workspace_id"],
    }


class Reader:
    """Calls made with the user's token, counted against REQUESTS and DEADLINE. Past either,
    or when Notion says to slow down (429), it stops and keeps what it read."""

    def __init__(self, http: httpx.Client, token: dict):
        self.http, self.token = http, token
        self.left, self.until = REQUESTS, time.monotonic() + DEADLINE

    def done(self) -> bool:
        return self.left <= 0 or time.monotonic() > self.until

    def call(self, method: str, path: str, **kwargs) -> dict | None:
        if self.done():
            return None
        self.left -= 1
        response = self.http.request(
            method,
            f"{API}{path}",
            headers={"Authorization": f"Bearer {self.token['token']}", "Notion-Version": VERSION},
            **kwargs,
        )
        if response.status_code == 429:
            self.left = 0
            return None
        if response.status_code in (400, 403, 404):  # a block it can't read: the rest still is
            return None
        return response.raise_for_status().json()


def plain(rich_text: list) -> str:
    return "".join(part.get("plain_text", "") for part in rich_text)


def title(page: dict) -> str:
    """A page's title: the property of type "title" (named "title", or as its database says)."""
    for value in page.get("properties", {}).values():
        if value.get("type") == "title":
            return plain(value["title"])
    return ""


def read(http: httpx.Client, settings: dict, token: dict) -> Read:
    reader = Reader(http, token)
    pages, cursor = [], None
    while len(pages) < PAGES:
        body = {
            "filter": {"property": "object", "value": "page"},
            "page_size": 100,
            "sort": {"timestamp": "last_edited_time", "direction": "descending"},
        }
        found = reader.call(
            "POST", "/search", json=body | ({"start_cursor": cursor} if cursor else {})
        )
        if not found:
            if not pages:  # refused or slowed down at once: not "nothing picked"
                raise SourceError("Notion didn't answer. Try again in a minute.")
            break
        pages += found["results"]
        if not found.get("has_more"):
            break
        cursor = found["next_cursor"]
    if not pages:
        raise NothingPicked("Pick at least one page.")
    lines, length, read_pages = [], 0, 0
    for page in pages[:PAGES]:
        if reader.done() or length > MAX_TEXT:
            break
        page_lines = [f"# {title(page)}", *blocks(reader, page["id"], 0)]
        lines += page_lines
        length += sum(len(line) for line in page_lines)
        read_pages += 1
    return Read(
        title=token["workspace"],
        detail=plural(read_pages, "page"),
        text=clean("\n".join(lines)),
        url=f"notion:{token['workspace_id']}",  # the workspace's id: Notion gives no link to it
    )


def blocks(reader: Reader, block_id: str, depth: int) -> list[str]:
    """The text of a page's or a block's children, nested blocks included up to DEPTH. Pages
    inside a page are read as pages of their own (the search finds them), not here."""
    lines, cursor = [], None
    while True:
        found = reader.call(
            "GET",
            f"/blocks/{block_id}/children",
            params={"page_size": 100} | ({"start_cursor": cursor} if cursor else {}),
        )
        if not found:
            return lines
        for block in found["results"]:
            kind = block.get("type", "")
            content = block.get(kind) or {}
            if content.get("rich_text"):
                lines.append(plain(content["rich_text"]))
            elif kind == "table_row":
                lines.append(" | ".join(plain(cell) for cell in content.get("cells", [])))
            if (
                block.get("has_children")
                and depth < DEPTH
                and kind not in ("child_page", "child_database")
            ):
                lines += blocks(reader, block["id"], depth + 1)
        if not found.get("has_more"):
            return lines
        cursor = found["next_cursor"]


def revoke(http: httpx.Client, settings: dict, token: dict) -> None:
    try:
        post(http, settings, "/oauth/revoke", {"token": token["token"]}).raise_for_status()
    except httpx.HTTPError as error:
        log.warning("notion token not revoked: %s", type(error).__name__)
