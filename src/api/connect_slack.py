"""Slack, through Rumi's Slack app (connect.py has the flow): the user's own messages in the
channels they pick, never anyone else's, nor direct messages.

Only the user's own words: what they write says what they work on, and other people in the
channel haven't agreed to share theirs. So Rumi asks Slack's search for "from:<the user> in:<the
channel>" (search.messages): other people's messages never reach Rumi at all, as they would by
reading a channel's history and keeping some of it. Slack also limits reading histories to 15
messages a minute for apps outside its Marketplace; its search isn't limited that way.

The scopes, all for the user's own token (no bot): search:read for the search, channels:read and
groups:read to list the public and private channels they're in, for the picker.
"""

import logging
import re
from urllib.parse import urlencode

import httpx
from connectors import NothingPicked, Read, SourceError, clean, plural

log = logging.getLogger("connect")

API = "https://slack.com/api/"
SCOPES = "search:read,channels:read,groups:read"
CHANNELS = 10  # picked at most
PAGES = 3  # of 100 messages, per channel, the newest first
LIST_PAGES = 5  # of 200 channels, for the picker


def authorize_url(settings: dict, redirect_uri: str, state: str) -> str:
    query = {
        "client_id": settings["client_id"],
        "user_scope": SCOPES,
        "redirect_uri": redirect_uri,
        "state": state,
    }
    return f"https://slack.com/oauth/v2/authorize?{urlencode(query)}"


def answer(response: httpx.Response) -> dict:
    """Slack's answer, or its error (Slack answers 200 with ok: false) as a SourceError."""
    if response.status_code == 429:
        raise SourceError("Slack is busy. Try again in a minute.")
    body = response.raise_for_status().json()
    if not body.get("ok"):
        log.warning("slack answered %s", body.get("error"))  # a code, like "invalid_auth"
        raise SourceError("Rumi couldn't read your Slack. Connect it again.")
    return body


def exchange(http: httpx.Client, settings: dict, code: str, redirect_uri: str) -> dict:
    body = answer(
        http.post(
            f"{API}oauth.v2.access",
            data={"code": code, "redirect_uri": redirect_uri},
            auth=(settings["client_id"], settings["client_secret"]),
        )
    )
    user = body["authed_user"]
    team = body["team"]
    return {
        "token": user["access_token"],
        "slack_user": user["id"],
        "team": team["name"],
        "team_id": team["id"],
    }


def call(http: httpx.Client, token: dict, method: str, **params) -> dict:
    return answer(
        http.get(
            f"{API}{method}", params=params, headers={"Authorization": f"Bearer {token['token']}"}
        )
    )


def channels(http: httpx.Client, token: dict) -> list[dict]:
    """The channels the user is in, public and private, by name: [{id, name, private}]."""
    found, cursor = [], ""
    for _ in range(LIST_PAGES):
        body = call(
            http,
            token,
            "users.conversations",
            types="public_channel,private_channel",
            exclude_archived="true",
            limit=200,
            cursor=cursor,
        )
        found += [
            {"id": c["id"], "name": c["name"], "private": c.get("is_private", False)}
            for c in body["channels"]
        ]
        cursor = body.get("response_metadata", {}).get("next_cursor")
        if not cursor:
            break
    return sorted(found, key=lambda c: c["name"])


def words(text: str) -> str:
    """A message as plain words: links and channels as their labels, mentions of people left
    out (their names aren't the user's to share)."""
    text = re.sub(r"<(?:https?://|#)[^<>|]*\|([^<>]*)>", r"\1", text)
    text = re.sub(r"<(https?://[^<>|]*)>", r"\1", text)
    return re.sub(r"<[@!][^<>]*>", "", text)


def read(http: httpx.Client, settings: dict, token: dict, picked: list[dict]) -> Read:
    """The user's own messages in the picked channels, the newest first. Slack's search takes a
    channel's name; only the matches in the picked channel itself (by id) are kept."""
    lines, count = [], 0
    for channel in picked:
        for page in range(1, PAGES + 1):
            query = f"from:<@{token['slack_user']}> in:{channel['name']}"
            try:
                body = call(http, token, "search.messages", query=query, count=100, page=page,
                            sort="timestamp", sort_dir="desc")["messages"]  # fmt: skip
            except SourceError:
                if not count:
                    raise
                break  # busy, say: what was read so far is kept
            for match in body.get("matches", []):
                if match.get("channel", {}).get("id") == channel["id"] and (
                    match.get("user") == token["slack_user"]
                ):
                    lines.append(words(match.get("text", "")))
                    count += 1
            if page >= body.get("paging", {}).get("pages", 0):
                break
    if not count:
        # The token is revoked by now: picking again needs a new connection.
        raise NothingPicked(
            "You haven't written in these channels. Connect Slack again to pick others."
        )
    return Read(
        title=token["team"],
        url=f"https://app.slack.com/client/{token['team_id']}",  # the workspace, by its id
        detail=f"{plural(len(picked), 'channel')}, {plural(count, 'message')}",
        text=clean("\n".join(lines)),
    )


def revoke(http: httpx.Client, settings: dict, token: dict) -> None:
    try:
        answer(http.get(f"{API}auth.revoke", headers={"Authorization": f"Bearer {token['token']}"}))
    except (httpx.HTTPError, SourceError) as error:
        log.warning("slack token not revoked: %s", type(error).__name__)
