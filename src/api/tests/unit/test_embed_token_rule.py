"""The identity token for embed: Cloud Run (https) gets one, the local service (http) not; it is
fetched once for requests arriving together, and an empty one is never kept."""

import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
import search


def sent_headers(monkeypatch, url: str) -> dict:
    """The headers embed_profile sends to the embed service at url."""
    sent = []

    def post(url, json, headers, timeout):
        sent.append(headers)
        return httpx.Response(200, json={"vectors": [[0.1]]}, request=httpx.Request("POST", url))

    monkeypatch.setattr(search, "EMBED_URL", url)
    monkeypatch.setattr(search.httpx, "post", post)
    search.embed_profile("accent classification")
    return sent[0]


def test_cloud_run_gets_a_token(monkeypatch):
    monkeypatch.setattr(search, "embed_token", lambda: "token")
    headers = sent_headers(monkeypatch, "https://embed-924630456969.us-east4.run.app")
    assert headers == {"Authorization": "Bearer token"}


def test_the_local_service_gets_no_token(monkeypatch):
    def no_token():
        raise AssertionError("no token for the local service: it needs no Google key")

    monkeypatch.setattr(search, "embed_token", no_token)
    assert sent_headers(monkeypatch, "http://embed:8080") == {}


@pytest.fixture
def no_token_yet(monkeypatch):
    """No token kept yet, and Google's credentials are a service account's."""
    monkeypatch.setattr(search, "_token", {"value": "", "expires": 0.0})
    monkeypatch.setattr(search.google.auth, "default", lambda: (object(), "rumi-ac215"))


def test_requests_arriving_together_share_one_fetch(monkeypatch, no_token_yet):
    fetches = []

    def fetch(request, audience):
        fetches.append(request.keywords)
        time.sleep(0.02)
        return "token"

    monkeypatch.setattr(search.id_token, "fetch_id_token", fetch)
    with ThreadPoolExecutor(8) as threads:
        assert set(threads.map(lambda _: search.embed_token(), range(8))) == {"token"}
    assert fetches == [{"timeout": 10}]  # one fetch, 10 s at most


def test_an_empty_token_is_never_kept(monkeypatch, no_token_yet):
    monkeypatch.setattr(search.id_token, "fetch_id_token", lambda request, audience: None)
    with pytest.raises(search.Unavailable, match="no identity token"):
        search.embed_token()
    assert search._token["expires"] == 0.0  # the next search tries again
