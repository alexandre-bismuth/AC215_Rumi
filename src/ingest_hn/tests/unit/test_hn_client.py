import json
import re

import hn_client
import httpx
import pytest
from hn_client import HNClient, stories


def hit(i: int) -> dict:
    return {"objectID": str(i), "title": f"Story {i}", "created_at_i": i}


def fake_api(answer, calls):
    """A fake Algolia: `answer(params)` gives the JSON to return; every request is recorded."""

    def handle(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        calls.append(params)
        status, body = answer(params)
        return httpx.Response(status, json=body)

    return HNClient(transport=httpx.MockTransport(handle))


def test_a_page_is_saved_then_reused(tmp_path):
    calls = []
    client = fake_api(lambda p: (200, {"hits": [hit(1)], "nbHits": 1}), calls)
    first = stories(client, 0, 86400, tmp_path)
    second = stories(client, 0, 86400, tmp_path)
    assert len(calls) == 1 and first == second
    assert first[0]["objectID"] == "1" and "fetched_at" in first[0]
    saved = json.loads((tmp_path / "stories_0_86400.json").read_text())
    assert saved["answer"]["hits"] == [hit(1)]  # the API's answer, unchanged


def test_refresh_asks_again(tmp_path):
    calls = []
    client = fake_api(lambda p: (200, {"hits": [hit(1)], "nbHits": 1}), calls)
    stories(client, 0, 86400, tmp_path)
    stories(client, 0, 86400, tmp_path, refresh=True)
    assert len(calls) == 2


def test_a_full_page_is_split_in_halves(tmp_path):
    calls = []

    def answer(params):
        start, end = map(int, re.findall(r"\d+", params["numericFilters"]))
        if end - start == 86400:  # the whole day overflows one page
            return 200, {"hits": [hit(1)], "nbHits": 2}
        return 200, {"hits": [hit(start)], "nbHits": 1}

    found = stories(fake_api(answer, calls), 0, 86400, tmp_path)
    assert [s["objectID"] for s in found] == ["0", "43200"]
    assert len(calls) == 3


def test_a_rate_limit_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(hn_client.time, "sleep", lambda s: None)
    answers = iter([(429, {}), (200, {"hits": [], "nbHits": 0})])
    calls = []
    assert stories(fake_api(lambda p: next(answers), calls), 0, 60, tmp_path) == []
    assert len(calls) == 2


def test_it_gives_up_after_repeated_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(hn_client.time, "sleep", lambda s: None)
    calls = []
    with pytest.raises(RuntimeError):
        stories(fake_api(lambda p: (503, {}), calls), 0, 60, tmp_path)
    assert len(calls) == hn_client.RETRIES
    assert not (tmp_path / "stories_0_60.json").exists()  # nothing half-saved
