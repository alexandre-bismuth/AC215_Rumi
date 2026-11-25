"""Which embed services get an identity token: Cloud Run (https) does, the local one (http) not."""

import httpx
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
