"""arxiv_client.py: the waits between requests, on a fake clock (no network, no sleeping)."""

from itertools import pairwise

import arxiv_client
import httpx
import pytest


@pytest.fixture
def client(monkeypatch):
    """A client whose clock only moves when it sleeps, and that records when it sends.

    It answers 200, or each status in `client.replies` first (e.g. a 429).
    """
    monkeypatch.setenv("ARXIV_CONTACT_EMAIL", "test@example.edu")
    clock = {"now": 100.0}
    monkeypatch.setattr(arxiv_client.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(arxiv_client.time, "sleep", lambda s: clock.update(now=clock["now"] + s))
    c = arxiv_client.ArxivClient()
    c.sent_at, c.replies = [], []

    def fake_get(url, params=None):
        c.sent_at.append(clock["now"])
        status, headers = c.replies.pop(0) if c.replies else (200, {})
        return httpx.Response(status, headers=headers, request=httpx.Request("GET", url))

    monkeypatch.setattr(c._http, "get", fake_get)
    return c


def gaps(times: list[float]) -> list[float]:
    return [round(b - a, 2) for a, b in pairwise(times)]


def test_api_requests_are_3_s_apart(client):
    for _ in range(3):
        client.get("https://export.arxiv.org/api/query")
    assert gaps(client.sent_at) == [3.0, 3.0]


def test_full_text_requests_are_1_s_apart(client):
    for _ in range(3):
        client.get("https://export.arxiv.org/html/2610.00001v1")
    assert gaps(client.sent_at) == [1.0, 1.0]


def test_a_429_waits_as_long_as_arxiv_asks(client):
    client.replies = [(429, {"Retry-After": "20"})]
    assert client.get("https://export.arxiv.org/html/2610.00001v1").status_code == 200
    assert gaps(client.sent_at) == [20.0]


def test_a_429_without_retry_after_waits_15_s(client):
    client.replies = [(429, {})]
    assert client.get("https://export.arxiv.org/html/2610.00001v1").status_code == 200
    assert gaps(client.sent_at) == [15.0]


def test_a_long_retry_after_is_capped_at_5_min(client):
    client.replies = [(503, {"Retry-After": "3600"})]
    assert client.get("https://export.arxiv.org/html/2610.00001v1").status_code == 200
    assert gaps(client.sent_at) == [300.0]


def test_a_4xx_other_than_429_is_an_answer_not_retried(client):
    # A bad query (400) stays bad: asking again for 45 s would change nothing.
    client.replies = [(400, {})]
    assert client.get("https://export.arxiv.org/api/query").status_code == 400
    assert len(client.sent_at) == 1


def test_the_listing_outlasts_a_refusal_of_a_few_minutes(client):
    # 12/10: arXiv answered 429 to the listing for over 45 s, and the edition failed.
    client.replies = [(429, {})] * 5
    assert client.get("https://export.arxiv.org/api/query").status_code == 200
    assert gaps(client.sent_at) == [15.0, 30.0, 60.0, 120.0, 240.0]


def test_full_text_still_gives_up_after_3_attempts(client):
    # One paper must not hold the run for minutes: it falls back to its PDF.
    client.replies = [(429, {})] * 5
    with pytest.raises(RuntimeError):
        client.get("https://export.arxiv.org/html/2610.00001v1")
    assert gaps(client.sent_at) == [15.0, 30.0]


def test_giving_up_still_raises_runtime_error(client):
    # download_fulltext catches it to fall back to the PDF.
    client.replies = [(503, {})] * 3
    with pytest.raises(RuntimeError, match="Giving up"):
        client.get("https://export.arxiv.org/html/2610.00001v1")
