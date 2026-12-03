import json
from datetime import date

import bluesky_client
import pytest
from bluesky_client import Refused, posts_naming, profiles
from fake import api, post, profile

DAY = date(2026, 10, 12)


def answer(*posts, total=None):
    return 200, {"posts": list(posts), "hitsTotal": len(posts) if total is None else total}


def test_an_answer_is_saved_then_reused(tmp_path):
    calls = []
    client = api(lambda p: answer(post(1, "hi")), calls=calls)
    first = posts_naming(client, ["2610.00001"], DAY, tmp_path)
    second = posts_naming(client, ["2610.00001"], DAY, tmp_path)
    assert len(calls) == 1 and first == second and "fetched_at" in first[0]
    (saved,) = [json.loads(f.read_text()) for f in tmp_path.glob("searchPosts_*.json")]
    assert saved["answer"]["posts"] == [post(1, "hi")]  # the API's answer, unchanged
    assert saved["params"]["q"] == "2610.00001"
    assert (saved["params"]["since"], saved["params"]["until"]) == ("2026-10-12", "2026-10-13")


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


def test_a_rate_limit_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(bluesky_client.time, "sleep", lambda s: None)
    answers = iter([(429, {}), answer()])
    calls = []
    assert posts_naming(api(lambda p: next(answers), calls=calls), ["1"], DAY, tmp_path) == []
    assert len(calls) == 2


def test_a_refusal_stops_at_once(tmp_path):
    calls = []
    with pytest.raises(Refused):
        posts_naming(api(lambda p: (403, {}), calls=calls), ["2610.00001"], DAY, tmp_path)
    assert len(calls) == 1 and not list(tmp_path.iterdir())


def test_it_gives_up_after_repeated_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(bluesky_client.time, "sleep", lambda s: None)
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
