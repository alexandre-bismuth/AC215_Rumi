"""Made-up Bluesky answers, shaped like the API's: no real account or post."""

import httpx
from bluesky_client import BlueskyClient


def post(
    n: int,
    text: str,
    handle: str = "reader.example.test",
    facets: list[str] = (),
    card: dict | None = None,
    labels: list[str] = (),
    author_labels: list[str] = (),
    likes: int = 2,
) -> dict:
    did = f"did:plc:author{n}"
    record = {
        "$type": "app.bsky.feed.post",
        "createdAt": "2026-10-12T10:00:00.000Z",
        "text": text,
        "facets": [
            {"features": [{"$type": "app.bsky.richtext.facet#link", "uri": uri}]} for uri in facets
        ],
    }
    if card:
        record["embed"] = {"$type": "app.bsky.embed.external", "external": card}
    return {
        "uri": f"at://{did}/app.bsky.feed.post/3mxpost{n}",
        "author": {"did": did, "handle": handle, "labels": [{"val": v} for v in author_labels]},
        "record": record,
        "likeCount": likes,
        "replyCount": 1,
        "labels": [{"val": v} for v in labels],
    }


def profile(did: str, handle: str, posts: int = 300, description: str = "") -> dict:
    return {
        "did": did,
        "handle": handle,
        "displayName": "",
        "description": description,
        "postsCount": posts,
        "createdAt": "2025-01-01T00:00:00.000Z",
        "labels": [],
    }


def api(search, profiles: dict[str, dict] | None = None, calls: list | None = None):
    """A fake Bluesky: `search(params)` gives (status, JSON) for a search; profiles are looked up
    by DID. Every request is recorded in `calls` as (method, params)."""
    calls = [] if calls is None else calls

    def handle(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        calls.append((method, request.url.params))
        if method == "app.bsky.feed.searchPosts":
            status, body = search(dict(request.url.params))
            return httpx.Response(status, json=body)
        found = [profiles[d] for d in request.url.params.get_list("actors") if d in profiles]
        return httpx.Response(200, json={"profiles": found})

    return BlueskyClient(transport=httpx.MockTransport(handle))


class NoNetwork(BlueskyClient):
    def __init__(self):
        pass

    def get(self, method, params):
        raise AssertionError("unexpected request")

    def close(self):
        pass
