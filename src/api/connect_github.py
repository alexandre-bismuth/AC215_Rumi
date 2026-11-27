"""GitHub, through Rumi's GitHub App (connect.py has the flow): the READMEs and docs of the
repositories the user picked, private ones included.

A GitHub App rather than an OAuth App: an OAuth App reaches private repositories only with the
`repo` scope, which can write to every one of them. The app asks for "Contents: read" (and
"Metadata: read") only, so its user token can only read, and only the repositories the user
picked when installing it ("Only select repositories").

The user signs in with GitHub's usual web flow, which can send them back to localhost too (the
sign-in during installation only goes to the first callback URL). If they haven't installed the
app yet, they are sent to install it and pick repositories; GitHub then opens the app's setup URL
(/connect/github on the live site), which signs them in again. Revoking the token after reading
leaves the installation: the user removes it in GitHub's settings. Rumi never holds the app's
private key, so it can't read anything without the user signing in again.
"""

import logging
import re
import time
from urllib.parse import quote, urlencode

import httpx
from connectors import Read, SourceError, clean, plural

log = logging.getLogger("connect")

AUTHORIZE = "https://github.com/login/oauth/authorize"
TOKEN = "https://github.com/login/oauth/access_token"
API = "https://api.github.com"
REPOS = 10  # repositories read, the most recently pushed of those picked
DOCS = 3  # files read in each besides its README, from docs/ (the shallowest first)
FILE_CHARS = 6_000  # of each file
FILE_BYTES = 1_000_000  # bigger files are skipped
DEADLINE = 30  # seconds of reading; past it, only the repositories' names and descriptions
README = re.compile(r"readme(?:\.(?:md|markdown|rst|txt))?", re.IGNORECASE)
DOC = re.compile(r"(?:docs?|documentation)/\S*\.(?:md|mdx|markdown|rst|txt)", re.IGNORECASE)


def authorize_url(settings: dict, redirect_uri: str, state: str) -> str:
    # No scopes: a GitHub App's permissions are set once, on the app (read-only).
    query = {"client_id": settings["client_id"], "redirect_uri": redirect_uri, "state": state}
    return f"{AUTHORIZE}?{urlencode(query)}"


def install_url(settings: dict) -> str:
    """Where the user installs the app and picks repositories (or changes which)."""
    return f"https://github.com/apps/{settings['slug']}/installations/new"


def exchange(http: httpx.Client, settings: dict, code: str, redirect_uri: str) -> dict:
    response = http.post(
        TOKEN,
        data={
            "client_id": settings["client_id"],
            "client_secret": settings["client_secret"],
            "code": code,
            "redirect_uri": redirect_uri,
        },
        headers={"Accept": "application/json"},
    )
    response.raise_for_status()
    return {"token": response.json()["access_token"]}  # an error answer has none: KeyError


def get(http: httpx.Client, token: dict, path: str, raw: bool = False, **params) -> httpx.Response:
    accept = "application/vnd.github.raw+json" if raw else "application/vnd.github+json"
    return http.get(
        f"{API}{path}",
        params=params,
        headers={
            "Authorization": f"Bearer {token['token']}",
            "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )


def read(http: httpx.Client, settings: dict, token: dict) -> Read | None:
    """The picked repositories' names, descriptions, READMEs and docs. None if the user has
    picked none yet (the app isn't installed): connect.py sends them to install it."""
    until = time.monotonic() + DEADLINE
    login = get(http, token, "/user").raise_for_status().json()["login"]
    installations = get(http, token, "/user/installations", per_page=100).raise_for_status()
    repos = {}
    # Only the app installed on the user's own account: an organization's installation would
    # also list its private repositories, which the user didn't pick for Rumi.
    own = [i for i in installations.json()["installations"] if i["account"]["login"] == login]
    for installation in own:
        listed = get(
            http, token, f"/user/installations/{installation['id']}/repositories", per_page=100
        ).raise_for_status()
        repos.update((repo["full_name"], repo) for repo in listed.json()["repositories"])
    if not repos:
        token["keep_grant"] = (
            True  # they sign in again right after installing: no second "Authorize"
        )
        return None
    newest = sorted(repos.values(), key=lambda repo: repo.get("pushed_at") or "", reverse=True)
    parts = []
    for repo in newest[:REPOS]:
        about = [repo["full_name"], repo.get("description") or ""]
        if repo.get("topics"):
            about.append("Topics: " + ", ".join(repo["topics"]))
        parts.append(". ".join(part for part in about if part))
        if time.monotonic() < until:
            parts += files(http, token, repo)
    text = clean("\n".join(parts))
    if not text:
        raise SourceError("Rumi found no text in these repositories.")
    return Read(
        title=f"github.com/{login}",
        detail=plural(min(len(repos), REPOS), "repository", "repositories"),
        text=text,
        url=f"https://github.com/{login}",
    )


def files(http: httpx.Client, token: dict, repo: dict) -> list[str]:
    """A repository's README and first few docs, each cut at FILE_CHARS. An empty repository
    has no tree (GitHub answers 409): nothing."""
    full, branch = repo["full_name"], repo.get("default_branch") or "HEAD"
    tree = get(http, token, f"/repos/{full}/git/trees/{quote(branch)}", recursive=1)
    if tree.status_code != 200:
        return []
    blobs = [
        t["path"]
        for t in tree.json().get("tree", [])
        if t["type"] == "blob" and t.get("size", 0) <= FILE_BYTES
    ]
    readme = [path for path in blobs if README.fullmatch(path)][:1]
    docs = sorted(
        (path for path in blobs if DOC.fullmatch(path)), key=lambda path: (path.count("/"), path)
    )[:DOCS]
    texts = []
    for path in readme + docs:
        response = get(http, token, f"/repos/{full}/contents/{quote(path)}", raw=True, ref=branch)
        if response.status_code == 200:
            texts.append(f"{full}/{path}\n{response.text[:FILE_CHARS]}")
    return texts


def revoke(http: httpx.Client, settings: dict, token: dict) -> None:
    """Delete the user's grant: their token, and the refresh token GitHub gives with it, so the
    next connection asks them to authorize Rumi again. Before they have installed the app, only
    the token: GitHub signs them in again once it's installed, without asking a second time."""
    path = "token" if token.get("keep_grant") else "grant"
    try:
        http.request(
            "DELETE",
            f"{API}/applications/{settings['client_id']}/{path}",
            auth=(settings["client_id"], settings["client_secret"]),
            json={"access_token": token["token"]},
            headers={"Accept": "application/vnd.github+json"},
        ).raise_for_status()
    except httpx.HTTPError as error:
        log.warning("github token not revoked: %s", type(error).__name__)
