import json
from datetime import date

import bluesky_client
import httpx
import pytest
from bluesky_client import BlueskyClient, Refused, current_posts, posts_naming, profiles
from fake import api, post, profile

DAY = date(2026, 10, 12)


def answer(*posts, total=None):
    return 200, {"posts": list(posts), "hitsTotal": len(posts) if total is None else total}


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    waits = []
    monkeypatch.setattr(bluesky_client.time, "sleep", waits.append)
    return waits


def test_an_answer_is_saved_then_reused(tmp_path):
    calls = []
    client = api(lambda p: answer(post(1, "hi")), calls=calls)
    first = posts_naming(client, ["2610.00001"], DAY, tmp_path)
    second = posts_naming(client, ["2610.00001"], DAY, tmp_path)
    assert len(calls) == 1 and first == second and "fetched_at" in first[0]
    (saved,) = [json.loads(f.read_text()) for f in tmp_path.glob("searchPosts_*.json")]
    assert saved["answer"]["posts"] == [post(1, "hi")]  # the API's answer, unchanged
    assert saved["params"]["q"] == "2610.00001"


@pytest.mark.parametrize(
    "kind, since, until",
    [
        (None, "2026-10-12T00:00:00Z", "2026-10-13T00:00:00Z"),  # unset: a UTC day
        ("utc", "2026-10-12T00:00:00Z", "2026-10-13T00:00:00Z"),
        # 8:00 am Eastern on 10/11 to 8:00 am on 10/12: 12:00 UTC in October (daylight time)
        ("edition", "2026-10-11T12:00:00Z", "2026-10-12T12:00:00Z"),
    ],
)
def test_the_search_covers_the_day(tmp_path, monkeypatch, kind, since, until):
    monkeypatch.delenv("RUMI_DAY_KIND", raising=False)
    if kind:
        monkeypatch.setenv("RUMI_DAY_KIND", kind)
    calls = []
    posts_naming(api(lambda p: answer(), calls=calls), ["2610.00001"], DAY, tmp_path)
    params = calls[0][1]
    assert (params["since"], params["until"]) == (since, until)


def test_refresh_asks_again(tmp_path):
    calls = []
    client = api(lambda p: answer(), calls=calls)
    posts_naming(client, ["2610.00001"], DAY, tmp_path)
    posts_naming(client, ["2610.00001"], DAY, tmp_path, refresh=True)
    assert len(calls) == 2


def test_ids_are_asked_thirty_at_a_time_and_a_post_comes_once(tmp_path):
    calls = []
    client = api(lambda p: answer(post(1, "names two ids")), calls=calls)
    ids = [f"2610.{n:05d}" for n in range(65)]
    found = posts_naming(client, ids, DAY, tmp_path)
    assert [len(params["q"].split(" | ")) for _, params in calls] == [30, 30, 5]
    assert len(found) == 1


def test_a_full_page_is_split_in_halves(tmp_path):
    calls = []

    def search(params):
        ids = params["q"].split(" | ")
        if len(ids) == 4:  # the whole question overflows one page
            return answer(post(0, "first of many"), total=101)
        return answer(*[post(int(i[-1]), i) for i in ids])

    ids = ["2610.00001", "2610.00002", "2610.00003", "2610.00004"]
    found = posts_naming(api(search, calls=calls), ids, DAY, tmp_path)
    assert sorted(p["record"]["text"] for p in found) == ids
    assert len(calls) == 3


def test_one_id_with_over_a_page_keeps_the_most_liked(tmp_path, caplog):
    client = api(lambda p: answer(post(1, "top"), total=250))
    found = posts_naming(client, ["2610.00001"], DAY, tmp_path)
    assert len(found) == 1 and "kept the most liked" in caplog.text


def test_a_rate_limit_waits_what_retry_after_asks(tmp_path, no_waiting):
    replies = iter(
        [
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, json={"posts": [], "hitsTotal": 0}),
        ]
    )
    client = BlueskyClient(transport=httpx.MockTransport(lambda request: next(replies)))
    assert posts_naming(client, ["1"], DAY, tmp_path) == []
    assert no_waiting == [7.0]


def test_a_timeout_is_retried(tmp_path, no_waiting):
    attempts = []

    def handle(request):
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"posts": [], "hitsTotal": 0})

    client = BlueskyClient(transport=httpx.MockTransport(handle))
    assert posts_naming(client, ["1"], DAY, tmp_path) == [] and len(attempts) == 2


def test_a_refusal_stops_at_once(tmp_path):
    calls = []
    with pytest.raises(Refused):
        posts_naming(api(lambda p: (403, {}), calls=calls), ["2610.00001"], DAY, tmp_path)
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_it_gives_up_after_repeated_errors(tmp_path):
    calls = []
    with pytest.raises(RuntimeError):
        posts_naming(api(lambda p: (503, {}), calls=calls), ["2610.00001"], DAY, tmp_path)
    assert len(calls) == bluesky_client.RETRIES


def test_profiles_are_asked_twenty_five_at_a_time(tmp_path):
    dids = [f"did:plc:a{n}" for n in range(30)]
    known = {did: profile(did, f"a{n}.example.test") for n, did in enumerate(dids)}
    calls = []
    found = profiles(api(None, known, calls), dids, tmp_path)
    assert found == known
    assert [len(params.get_list("actors")) for _, params in calls] == [25, 5]


def test_current_posts_returns_what_bluesky_still_shows(tmp_path):
    shown = {p["uri"]: p for p in (post(1, "a"), post(2, "b"))}
    uris = [*shown, "at://did:plc:gone/app.bsky.feed.post/3mxgone"]
    client = api(posts=lambda asked: (200, {"posts": [shown[u] for u in asked if u in shown]}))
    found = current_posts(client, uris, tmp_path)
    assert sorted(found) == sorted(shown) and all("fetched_at" in p for p in found.values())


def test_current_posts_distrusts_an_answer_with_posts_not_asked(tmp_path):
    client = api(posts=lambda asked: (200, {"posts": [post(9, "not asked")]}))
    with pytest.raises(RuntimeError):
        current_posts(client, [post(1, "a")["uri"]], tmp_path)
