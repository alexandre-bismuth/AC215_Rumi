"""Connecting an account through OAuth (GitHub, Notion, Slack), as a one-shot import: the user
signs in to the provider and picks what to share, Rumi reads the text of what was picked, keeps
only that text as a source (sources.py), and revokes the token. No token is stored: to update a
source, the user connects again, which replaces what was read the last time.

The flow, through the frontend (src/frontend/app/connect/):
1. POST /connect/{provider}: the provider's page where the user signs in and picks, with a
   `state` sealed for this user and provider, valid 10 minutes.
2. The provider sends the user back to APP_URL/connect/{provider}/callback with a code and that
   state. The frontend posts both here (POST /connect/{provider}/finish) with the user's sign-in.
3. Here: the state must be this provider's, unexpired, and sealed for the user signed in now, so
   another site can't make someone import an account into theirs, or theirs into someone's
   (CSRF). The code becomes a token, the token reads what was picked, and the token is revoked,
   even when the reading failed.
Slack's sign-in page has no picker: step 3 seals the token for 15 minutes instead, which the
frontend keeps in an httpOnly cookie while it lists the user's channels (POST
/connect/slack/channels) and the user picks some (POST /connect/slack/import). Abandoned, the
seal expires, and so does the token: Slack's user tokens rotate (12 hours).

Each provider's app is made once (oauth-apps/README.md). Its client id and secret come from the
env var <PROVIDER>_OAUTH (from Secret Manager on Cloud Run) or the file
/secrets/<provider>-oauth.json (make app): JSON {"client_id": ..., "client_secret": ...}, and the
GitHub App's "slug". A provider without them isn't offered. Secrets never leave the API.
"""

import base64
import hashlib
import json
import logging
import os
import secrets
from pathlib import Path
from typing import Annotated, Literal

import connect_github
import connect_notion
import connect_slack
import connectors
import httpx
import onboarding
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from models import User
from pydantic import BaseModel, Field
from users import get_current_user

log = logging.getLogger("connect")
router = APIRouter()
CurrentUser = Annotated[User, Depends(get_current_user)]

PROVIDERS = {"github": connect_github, "notion": connect_notion, "slack": connect_slack}
SECRETS = Path("/secrets")  # make app mounts ../secrets here
STATE_TTL = 600  # seconds from the start to the provider's callback
PENDING_TTL = 900  # seconds from Slack's callback to the user's pick
# The frontend's address, where providers send the user back. Each provider's app lists the
# callback on the live frontend and on http://localhost:3000.
APP_URL = os.environ.get("APP_URL", "http://localhost:3000")


def config(provider: str) -> dict | None:
    """The provider's client id and secret (and GitHub's slug), or None if it isn't set up."""
    raw = os.environ.get(f"{provider.upper()}_OAUTH")
    file = SECRETS / f"{provider}-oauth.json"
    if not raw and file.is_file():
        raw = file.read_text()
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if parsed.get("client_id") and parsed.get("client_secret"):
            return parsed
    except (ValueError, AttributeError):
        pass
    log.warning(
        "%s isn't offered: its OAuth setting isn't JSON with a client id and secret", provider
    )
    return None


def configured() -> list[str]:
    return [provider for provider in PROVIDERS if config(provider)]


def provider_or_404(provider: str) -> tuple:
    settings = config(provider) if provider in PROVIDERS else None
    if not settings:
        raise HTTPException(404, "No such account to connect")
    return PROVIDERS[provider], settings


def redirect_uri(provider: str) -> str:
    return f"{APP_URL}/connect/{provider}/callback"


def client() -> httpx.Client:
    """For the providers' APIs; the tests replace it with stand-ins."""
    return httpx.Client(headers=connectors.HEADERS, timeout=10, trust_env=False)


# A sealed value: encrypted and signed (Fernet) with a key made from the provider's client
# secret, so it needs no secret of its own, and it can't be read, made or changed elsewhere.


def fernet(settings: dict) -> Fernet:
    digest = hashlib.sha256(b"rumi-connect\n" + settings["client_secret"].encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def seal(settings: dict, value: dict) -> str:
    return fernet(settings).encrypt(json.dumps(value).encode()).decode()


def unseal(settings: dict, sealed: str, ttl: int, user: User, provider: str) -> dict:
    """What was sealed, if it is recent and was sealed for this user and provider."""
    try:
        value = json.loads(fernet(settings).decrypt(sealed.encode(), ttl=ttl))
    except (InvalidToken, ValueError):
        value = {}
    if value.get("user") != user.id or value.get("provider") != provider:
        raise HTTPException(422, "expired")
    return value


# --- Routes ---


class Start(BaseModel):
    url: str  # the provider's page, where the user signs in and picks


class Finish(BaseModel):
    state: str = Field(max_length=2_000)
    code: str | None = Field(default=None, max_length=500)  # none when the user declined


class Finished(BaseModel):
    """GitHub and Notion: the source added, or (GitHub, nothing picked yet) the page where the
    user installs the app on the repositories they pick. Slack: the token, sealed."""

    source: onboarding.Source | None = None
    install: str | None = None
    pending: str | None = None


class Channel(BaseModel):
    id: str
    name: str
    private: bool


class Pending(BaseModel):
    pending: str = Field(max_length=4_000)


class SlackPick(Pending):
    channels: list[Annotated[str, Field(pattern=r"^[CG][A-Z0-9]{1,20}$")]] = Field(
        min_length=1, max_length=connect_slack.CHANNELS
    )


@router.get("/connect")
def list_providers(user: CurrentUser) -> list[str]:
    """The accounts that can be connected here: those whose app is set up."""
    return configured()


@router.post("/connect/{provider}")
def start(provider: Literal["github", "notion", "slack"], user: CurrentUser) -> Start:
    module, settings = provider_or_404(provider)
    onboarding.check_room(user, replacing=provider)
    state = seal(
        settings, {"user": user.id, "provider": provider, "nonce": secrets.token_urlsafe(8)}
    )
    return Start(url=module.authorize_url(settings, redirect_uri(provider), state))


@router.post("/connect/{provider}/finish")
def finish(
    provider: Literal["github", "notion", "slack"], body: Finish, user: CurrentUser
) -> Finished:
    """The provider's callback. Its errors are words the frontend maps to its own messages:
    "expired" (the state), "declined", "empty" (nothing picked) and "failed"."""
    module, settings = provider_or_404(provider)
    unseal(settings, body.state, STATE_TTL, user, provider)
    if not body.code:
        raise HTTPException(422, "declined")
    with client() as http:
        try:
            token = module.exchange(http, settings, body.code, redirect_uri(provider))
        except (connectors.SourceError, httpx.HTTPError, KeyError, ValueError) as error:
            log.warning("%s sign-in failed: %s", provider, type(error).__name__)
            raise HTTPException(422, "failed") from None
        if provider == "slack":  # read once the user picks channels
            return Finished(
                pending=seal(settings, {"user": user.id, "provider": provider, **token})
            )
        try:
            read = read_safely(provider, lambda: module.read(http, settings, token))
        finally:
            module.revoke(http, settings, token)
    if not read:
        return Finished(install=connect_github.install_url(settings))
    return Finished(source=onboarding.save(user, provider, read, replace=True))


def read_safely(provider: str, work):
    """Run a provider's read; its failures become the "empty" and "failed" answers."""
    try:
        return work()
    except connectors.NothingPicked:
        error = "empty"
    except (connectors.SourceError, httpx.HTTPError, KeyError, ValueError, TypeError) as caught:
        log.warning("%s read failed: %s", provider, type(caught).__name__)
        error = "failed"
    raise HTTPException(422, error)


def slack_token(body: Pending, user: User) -> tuple[dict, dict]:
    """Slack's settings, and the token the user's cookie holds, if still theirs and recent."""
    _, settings = provider_or_404("slack")
    try:
        token = unseal(settings, body.pending, PENDING_TTL, user, "slack")
    except HTTPException:
        token = {}
    if "token" not in token:  # also a sign-in's state, sealed with the same key but no token
        raise HTTPException(422, "That took too long. Connect Slack again.")
    return settings, token


@router.post("/connect/slack/channels")
def slack_channels(body: Pending, user: CurrentUser) -> list[Channel]:
    """The channels the user is in, to pick from. If Slack won't list them, the token is
    revoked: the user connects again."""
    settings, token = slack_token(body, user)
    with client() as http:
        try:
            return connect_slack.channels(http, token)
        except (connectors.SourceError, httpx.HTTPError, KeyError, ValueError) as error:
            log.warning("slack channels failed: %s", type(error).__name__)
            connect_slack.revoke(http, settings, token)
            raise HTTPException(
                422, "Rumi couldn't list your Slack channels. Connect it again."
            ) from None


@router.post("/connect/slack/import")
def slack_import(body: SlackPick, user: CurrentUser) -> onboarding.Source:
    """The channels the user picked: their own messages in them. The token is revoked after."""
    settings, token = slack_token(body, user)
    with client() as http:
        try:
            onboarding.check_room(user, replacing="slack")  # inside: the token is revoked anyway
            channels = {c["id"]: c for c in connect_slack.channels(http, token)}
            picked = [channels[i] for i in dict.fromkeys(body.channels) if i in channels]
            if not picked:
                raise connectors.SourceError("Pick channels from the list.")
            read = connect_slack.read(http, settings, token, picked)
        except connectors.SourceError as error:
            raise HTTPException(422, str(error)) from None
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
            log.warning("slack read failed: %s", type(error).__name__)
            raise HTTPException(422, "Rumi couldn't read your Slack. Try again.") from None
        finally:
            connect_slack.revoke(http, settings, token)
    return onboarding.save(user, "slack", read, replace=True)


@router.post("/connect/slack/cancel", status_code=204)
def slack_cancel(body: Pending, user: CurrentUser) -> None:
    """The user closed Slack's picker: the token is revoked now rather than left to expire."""
    try:
        settings, token = slack_token(body, user)
    except HTTPException:
        return  # expired or not theirs: nothing to revoke
    with client() as http:
        connect_slack.revoke(http, settings, token)
