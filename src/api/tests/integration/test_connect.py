"""Connecting GitHub, Notion and Slack (connect.py and its connect_*.py modules), on a real
Postgres, against stand-ins for the providers: no test goes on the internet.

Skipped unless TEST_DATABASE_URL is set, as in test_onboarding.py, whose fixtures these share.
"""

import json
import logging
from urllib.parse import parse_qs, urlparse

import connect
import httpx
import pytest
import sources
from tests.integration import test_onboarding
from tests.integration.test_onboarding import as_user

# test_onboarding.py's fixtures: the test schema, the API's client, signed in as the dev user.
db, client = test_onboarding.db, test_onboarding.client
signed_in_as_dev = test_onboarding.signed_in_as_dev

pytestmark = pytest.mark.skipif(
    not __import__("os").environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL is not set"
)

SETTINGS = {
    "github": {"client_id": "gh-id", "client_secret": "gh-secret", "slug": "rumi-papers"},
    "notion": {"client_id": "no-id", "client_secret": "no-secret"},
    "slack": {"client_id": "sl-id", "client_secret": "sl-secret"},
}
TOKENS = {"github": "ghu_TOKEN", "notion": "ntn_TOKEN", "slack": "xoxe.xoxp-TOKEN"}


class Provider:
    """The providers' APIs: `answers` maps "METHOD host/path" to a JSON answer (or a Response),
    `sent` keeps every request, `revoked` the tokens revoked."""

    def __init__(self):
        self.sent, self.revoked = [], []
        self.answers = {
            # GitHub
            "POST github.com/login/oauth/access_token": {"access_token": TOKENS["github"]},
            "GET api.github.com/user": {"login": "ada"},
            "GET api.github.com/user/installations": {"installations": [
                {"id": 7, "account": {"login": "ada"}},
            ]},
            "GET api.github.com/user/installations/7/repositories": {"repositories": [
                {"full_name": "ada/old", "pushed_at": "2025-01-01", "default_branch": "main"},
                {"full_name": "ada/rumi", "pushed_at": "2026-11-01", "default_branch": "main",
                 "description": "Private paper ranker", "topics": ["retrieval"], "private": True},
            ]},
            "GET api.github.com/repos/ada/rumi/git/trees/main": {"tree": [
                {"path": "README.md", "type": "blob", "size": 40},
                {"path": "docs/deep/more.md", "type": "blob", "size": 40},
                {"path": "docs/guide.md", "type": "blob", "size": 40},
                {"path": "docs/huge.md", "type": "blob", "size": 9_000_000},
                {"path": "src/rank.py", "type": "blob", "size": 40},
            ]},
            "GET api.github.com/repos/ada/old/git/trees/main": httpx.Response(409),  # empty repo
            "GET api.github.com/repos/ada/rumi/contents/README.md": httpx.Response(200, text="# Rumi\nRanks papers."),
            "GET api.github.com/repos/ada/rumi/contents/docs/guide.md": httpx.Response(200, text="Late interaction."),
            "GET api.github.com/repos/ada/rumi/contents/docs/deep/more.md": httpx.Response(200, text="Deeper."),
            # Notion
            "POST api.notion.com/v1/oauth/token": {"access_token": TOKENS["notion"], "workspace_name": "Lab",
                                                   "workspace_id": "w-1"},
            "POST api.notion.com/v1/search": {"results": [
                {"id": "p1", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Ideas"}]}}},
            ], "has_more": False},
            "GET api.notion.com/v1/blocks/p1/children": {"results": [
                {"id": "b1", "type": "heading_1", "heading_1": {"rich_text": [{"plain_text": "RAG"}]}},
                {"id": "b2", "type": "toggle", "has_children": True,
                 "toggle": {"rich_text": [{"plain_text": "Open questions"}]}},
                {"id": "b3", "type": "child_page", "has_children": True, "child_page": {"title": "Sub"}},
            ], "has_more": False},
            "GET api.notion.com/v1/blocks/b2/children": {"results": [
                {"id": "b4", "type": "table_row", "table_row": {"cells": [[{"plain_text": "a"}], [{"plain_text": "b"}]]}},
            ], "has_more": False},
            # Slack
            "POST slack.com/api/oauth.v2.access": {"ok": True, "team": {"name": "Lab", "id": "T1"},
                "authed_user": {"id": "U1", "access_token": TOKENS["slack"]}},
            "GET slack.com/api/users.conversations": {"ok": True, "channels": [
                {"id": "C2", "name": "reading", "is_private": False},
                {"id": "G1", "name": "core", "is_private": True},
            ]},
            "GET slack.com/api/search.messages": {"ok": True, "messages": {"matches": [
                {"channel": {"id": "C2"}, "user": "U1", "text": "Try <https://arxiv.org|ColBERT> <@U9>"},
                {"channel": {"id": "C9"}, "user": "U1", "text": "same name, another channel"},
                {"channel": {"id": "C2"}, "user": "U9", "text": "someone else"},
            ], "paging": {"pages": 1}}},
            "GET slack.com/api/auth.revoke": {"ok": True, "revoked": True},
        }  # fmt: skip

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(request)
        key = f"{request.method} {request.url.host}{request.url.path}"
        if key.endswith(("/grant", "/gh-id/token", "/oauth/revoke")):
            self.revoked.append(json.loads(request.content))
            return httpx.Response(204 if "github" in key else 200, json={})
        if key == "GET slack.com/api/auth.revoke":
            self.revoked.append(request.headers["authorization"])
        answer = self.answers.get(key, httpx.Response(404))
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    def calls(self, path: str) -> list[httpx.Request]:
        return [r for r in self.sent if r.url.path.endswith(path)]


@pytest.fixture
def provider(monkeypatch, tmp_path, caplog):
    """Every provider set up (from env vars), answered by a stand-in. Logs are captured down to
    INFO, where request URLs would be (no_token_kept)."""
    caplog.set_level(logging.INFO)
    for name, settings in SETTINGS.items():
        monkeypatch.setenv(f"{name.upper()}_OAUTH", json.dumps(settings))
    monkeypatch.setattr(connect, "SECRETS", tmp_path)
    fake = Provider()
    monkeypatch.setattr(
        connect, "client", lambda: httpx.Client(transport=httpx.MockTransport(fake))
    )
    return fake


def start(client, name: str) -> dict:
    """The provider's page Rumi sends the user to, as its query's values."""
    response = client.post(f"/connect/{name}")
    assert response.status_code == 200, response.text
    url = urlparse(response.json()["url"])
    return {key: values[0] for key, values in parse_qs(url.query).items()} | {"host": url.hostname}


def finish(client, name: str, code: str | None = "the-code", state: str | None = None):
    state = state or start(client, name)["state"]
    return client.post(f"/connect/{name}/finish", json={"code": code, "state": state})


def stored(db) -> list[dict]:
    return db.execute(
        "SELECT kind, title, detail, url, text FROM sources ORDER BY source_id"
    ).fetchall()


def no_token_kept(db, caplog):
    """No token, code or client secret in the database or the logs. Nor, in the logs, what a
    request's URL says: a private repository's path, a channel's name (httpx logs each URL at
    INFO, unless main.py quiets it)."""
    kept = json.dumps(stored(db)) + caplog.text
    assert not any(secret in kept for secret in [*TOKENS.values(), "the-code", "gh-secret"])
    assert "ada/rumi" not in caplog.text and "reading" not in caplog.text


# --- Settings ---


def test_only_providers_set_up_are_offered(client, monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(connect, "SECRETS", tmp_path)
    for name in SETTINGS:
        monkeypatch.delenv(f"{name.upper()}_OAUTH", raising=False)
    assert client.get("/connect").json() == []
    assert client.post("/connect/github").status_code == 404

    monkeypatch.setenv("NOTION_OAUTH", json.dumps(SETTINGS["notion"]))
    (tmp_path / "slack-oauth.json").write_text(json.dumps(SETTINGS["slack"]))  # make app's file
    monkeypatch.setenv("GITHUB_OAUTH", '{"client_id": "gh-id"}')  # no secret
    assert client.get("/connect").json() == ["notion", "slack"]
    assert "github isn't offered" in caplog.text


def test_the_providers_pages_ask_for_read_only_access_and_come_back_here(client, provider):
    github = start(client, "github")
    assert github["host"] == "github.com" and "scope" not in github  # the app's own permissions
    assert github["redirect_uri"] == "http://localhost:3000/connect/github/callback"
    notion = start(client, "notion")
    assert (notion["client_id"], notion["owner"]) == ("no-id", "user")
    slack = start(client, "slack")
    assert slack["user_scope"] == "search:read,channels:read,groups:read" and "scope" not in slack


# --- The state (CSRF) ---


def test_a_state_works_only_for_the_user_and_provider_it_was_made_for(client, provider):
    state = start(client, "github")["state"]
    as_user("someone-else")
    assert finish(client, "github", state=state).json()["detail"] == "expired"
    as_user("dev-user")
    assert finish(client, "notion", state=state).json()["detail"] == "expired"
    assert finish(client, "github", state=state[:-4] + "AAAA").json()["detail"] == "expired"
    assert not provider.calls("/access_token")  # the code was never sent anywhere


def test_a_state_expires(client, provider, monkeypatch):
    state = start(client, "github")["state"]
    monkeypatch.setattr(connect, "STATE_TTL", -1)
    assert finish(client, "github", state=state).json()["detail"] == "expired"


def test_declining_on_the_providers_page_adds_nothing(client, provider, db):
    response = finish(client, "notion", code=None)
    assert (response.status_code, response.json()["detail"]) == (422, "declined")
    assert stored(db) == []


# --- GitHub ---


def test_github_reads_the_picked_repositories_then_revokes_the_token(client, provider, db, caplog):
    source = finish(client, "github").json()["source"]
    assert (source["kind"], source["title"], source["detail"]) == (
        "github",
        "github.com/ada",
        "2 repositories",
    )
    text = stored(db)[0]["text"]
    # The newest first; its README, then docs/ the shallowest first; no code, nothing too big.
    assert text.startswith(
        "ada/rumi. Private paper ranker. Topics: retrieval\nada/rumi/README.md\n# Rumi"
    )
    assert text.index("docs/guide.md") < text.index("docs/deep/more.md")
    assert "rank.py" not in text and "huge" not in text
    assert text.endswith("ada/old")
    assert provider.revoked == [{"access_token": TOKENS["github"]}]
    assert provider.calls("/grant")[0].headers["authorization"].startswith("Basic ")
    assert all(r.method in ("GET", "POST", "DELETE") for r in provider.sent)  # nothing written
    no_token_kept(db, caplog)


def test_github_skips_an_organizations_installation(client, provider, db):
    # The organization's admin installed the app on all its repositories: a member's token lists
    # them too, but the member didn't pick them for Rumi.
    provider.answers["GET api.github.com/user/installations"]["installations"].append(
        {"id": 8, "account": {"login": "big-lab"}}
    )
    provider.answers["GET api.github.com/user/installations/8/repositories"] = {
        "repositories": [{"full_name": "big-lab/secret", "pushed_at": "2026-11-20"}]
    }
    finish(client, "github")
    assert "big-lab" not in stored(db)[0]["text"]
    assert not [r for r in provider.sent if "/installations/8/" in r.url.path]


def test_github_without_picked_repositories_sends_the_user_to_install_the_app(client, provider, db):
    provider.answers["GET api.github.com/user/installations"] = {"installations": []}
    answer = finish(client, "github").json()
    assert answer["install"] == "https://github.com/apps/rumi-papers/installations/new"
    assert answer["source"] is None and stored(db) == []
    # The token is revoked, but not the grant: after installing, GitHub signs the user in again
    # without a second "Authorize".
    assert provider.revoked and provider.calls("/gh-id/token") and not provider.calls("/grant")


def test_a_failed_read_still_revokes_the_token(client, provider, db, caplog):
    provider.answers["GET api.github.com/user/installations"] = httpx.Response(500)
    response = finish(client, "github")
    assert (response.status_code, response.json()["detail"]) == (422, "failed")
    assert provider.revoked and stored(db) == []
    no_token_kept(db, caplog)


def test_a_refused_code_fails_without_reading(client, provider):
    provider.answers["POST github.com/login/oauth/access_token"] = {
        "error": "bad_verification_code"
    }
    assert finish(client, "github").json()["detail"] == "failed"
    assert not provider.calls("/user")


def test_connecting_again_replaces_what_was_read(client, provider, db, monkeypatch):
    finish(client, "github")
    monkeypatch.setattr(sources, "MAX_SOURCES", 1)  # full: connecting the same account still works
    provider.answers["GET api.github.com/user/installations/7/repositories"]["repositories"].pop()
    assert finish(client, "github").json()["source"]["detail"] == "1 repository"
    assert len(stored(db)) == 1
    assert client.post("/connect/notion").status_code == 409  # a new one needs room


def test_another_account_of_the_same_kind_needs_room(client, provider, db, monkeypatch):
    finish(client, "notion")
    monkeypatch.setattr(sources, "MAX_SOURCES", 1)
    provider.answers["POST api.notion.com/v1/oauth/token"]["workspace_id"] = "w-2"
    response = finish(client, "notion")  # allowed to start: it might have been the same one
    assert response.status_code == 409 and provider.revoked
    assert [row["url"] for row in stored(db)] == ["notion:w-1"]


def test_accounts_are_told_apart_by_id_not_by_name(client, provider, db):
    finish(client, "notion")
    provider.answers["POST api.notion.com/v1/oauth/token"]["workspace_id"] = "w-2"  # also "Lab"
    finish(client, "notion")
    finish(client, "notion")  # w-2 again: replaces its own read only
    assert [(row["title"], row["url"]) for row in stored(db)] == [
        ("Lab", "notion:w-1"), ("Lab", "notion:w-2")]  # fmt: skip
    pending = finish(client, "slack").json()["pending"]
    client.post("/connect/slack/import", json={"pending": pending, "channels": ["C2"]})
    assert stored(db)[-1]["url"] == "https://app.slack.com/client/T1"


# --- Notion ---


def test_notion_reads_the_picked_pages_with_their_nested_blocks(client, provider, db, caplog):
    source = finish(client, "notion").json()["source"]
    assert (source["kind"], source["title"], source["detail"]) == ("notion", "Lab", "1 page")
    assert stored(db)[0]["text"] == "# Ideas\nRAG\nOpen questions\na | b"  # not the child page's
    assert provider.revoked == [{"token": TOKENS["notion"]}]
    assert provider.calls("/search")[0].headers["notion-version"] == "2026-03-11"
    no_token_kept(db, caplog)


def test_notion_with_no_page_picked_says_so(client, provider, db):
    provider.answers["POST api.notion.com/v1/search"] = {"results": [], "has_more": False}
    assert finish(client, "notion").json()["detail"] == "empty"
    assert provider.revoked and stored(db) == []


@pytest.mark.parametrize("status", [400, 403, 429])
def test_notion_refusing_the_search_is_a_failure_not_an_empty_pick(client, provider, status):
    provider.answers["POST api.notion.com/v1/search"] = httpx.Response(status)
    assert finish(client, "notion").json()["detail"] == "failed"
    assert provider.revoked


@pytest.mark.parametrize("status", [429, 404])
def test_notion_keeps_what_it_read_when_slowed_down_or_refused_a_block(
    client, provider, db, status
):
    provider.answers["GET api.notion.com/v1/blocks/b2/children"] = httpx.Response(status)
    finish(client, "notion")
    assert stored(db)[0]["text"] == "# Ideas\nRAG\nOpen questions"


# --- Slack ---


def test_slack_lists_channels_then_reads_only_the_users_own_messages(client, provider, db, caplog):
    answer = finish(client, "slack").json()
    assert TOKENS["slack"] not in answer["pending"] and not provider.revoked  # sealed until picked
    channels = client.post("/connect/slack/channels", json={"pending": answer["pending"]}).json()
    assert channels == [{"id": "G1", "name": "core", "private": True},
                        {"id": "C2", "name": "reading", "private": False}]  # fmt: skip
    source = client.post(
        "/connect/slack/import", json={"pending": answer["pending"], "channels": ["C2"]}
    )
    assert source.json()["detail"] == "1 channel, 1 message"
    assert stored(db)[0]["text"] == "Try ColBERT"  # not the other channel's, nor someone else's
    query = provider.calls("search.messages")[0].url.params["query"]
    assert query == "from:<@U1> in:reading"  # so other people's messages never reach Rumi
    assert provider.revoked == [f"Bearer {TOKENS['slack']}"]
    no_token_kept(db, caplog)


def test_slack_picks_must_be_the_users_channels_and_their_own_pick(client, provider, db):
    pending = finish(client, "slack").json()["pending"]
    response = client.post("/connect/slack/import", json={"pending": pending, "channels": ["C777"]})
    assert response.json()["detail"] == "Pick channels from the list."
    as_user("someone-else")
    response = client.post("/connect/slack/import", json={"pending": pending, "channels": ["C2"]})
    assert response.json()["detail"] == "That took too long. Connect Slack again."
    assert stored(db) == []


def test_slack_without_own_messages_in_the_picked_channels_says_so(client, provider, db):
    pending = finish(client, "slack").json()["pending"]
    response = client.post("/connect/slack/import", json={"pending": pending, "channels": ["G1"]})
    assert "haven't written in these channels" in response.json()["detail"]
    assert provider.revoked


def test_when_slack_wont_list_channels_the_token_is_revoked(client, provider):
    pending = finish(client, "slack").json()["pending"]
    provider.answers["GET slack.com/api/users.conversations"] = {
        "ok": False,
        "error": "invalid_auth",
    }
    response = client.post("/connect/slack/channels", json={"pending": pending})
    assert "Connect it again" in response.json()["detail"]
    assert provider.revoked == [f"Bearer {TOKENS['slack']}"]


def test_closing_slacks_picker_revokes_the_token(client, provider):
    pending = finish(client, "slack").json()["pending"]
    assert client.post("/connect/slack/cancel", json={"pending": pending}).status_code == 204
    assert provider.revoked == [f"Bearer {TOKENS['slack']}"]


def test_a_sign_in_state_isnt_taken_for_slacks_token(client, provider):
    # Both are sealed with Slack's key, but a state holds no token.
    state = start(client, "slack")["state"]
    for route in ("channels", "import"):
        body = {"pending": state} | ({"channels": ["C1"]} if route == "import" else {})
        response = client.post(f"/connect/slack/{route}", json=body)
        assert response.status_code == 422, (route, response.text)
    assert client.post("/connect/slack/cancel", json={"pending": state}).status_code == 204
    assert provider.revoked == []  # nothing to revoke, and no error
