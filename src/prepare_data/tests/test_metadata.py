import json

import httpx
import metadata
import pytest
from metadata import ArxivApi, fetch_metadata, parse_feed


def feed(papers: dict[str, str]) -> bytes:
    """An Atom feed like the arXiv API's (checked on a real response, 11/06): {id: title}."""
    entries = "".join(
        f"<entry><id>http://arxiv.org/abs/{arxiv_id}v2</id>"
        f"<title>{title}\n  part two</title><summary>  An   abstract\n of {title}. </summary></entry>"
        for arxiv_id, title in papers.items()
    )
    return f'<feed xmlns="http://www.w3.org/2005/Atom">{entries}</feed>'.encode()


class FakeApi:
    """Answers like arXiv for the ids in `known`, and counts requests."""

    def __init__(self, known: set[str]):
        self.known = known
        self.requests: list[list[str]] = []

    def fetch(self, ids):
        self.requests.append(ids)
        return feed({i: f"Title {i}" for i in ids if i in self.known})


@pytest.fixture(autouse=True)
def no_sleeping(monkeypatch):
    waits = []
    monkeypatch.setattr(metadata.time, "sleep", waits.append)
    return waits


def test_parse_feed_strips_versions_and_whitespace():
    papers = parse_feed(feed({"2004.12909": "A", "hep-th/9901001": "B"}))
    assert papers == {
        "2004.12909": {"title": "A part two", "abstract": "An abstract of A."},
        "hep-th/9901001": {"title": "B part two", "abstract": "An abstract of B."},
    }


def test_fetch_asks_in_batches_of_100_and_marks_unknown_papers(tmp_path):
    ids = [f"2410.{i:05d}" for i in range(250)]
    api = FakeApi(known=set(ids[1:]))
    papers, stats = fetch_metadata(ids, tmp_path / "metadata.jsonl", api)
    assert [len(r) for r in api.requests] == [100, 100, 50]
    assert papers["2410.00000"] is None
    assert papers["2410.00001"]["title"] == "Title 2410.00001 part two"
    assert stats == {"papers": 250, "from_cache": 0, "fetched": 250, "unknown_to_arxiv": 1}


def test_a_rerun_reads_the_cache_and_asks_only_for_new_papers(tmp_path):
    cache = tmp_path / "metadata.jsonl"
    fetch_metadata(["2410.00001", "2410.00002"], cache, FakeApi({"2410.00001"}))
    api = FakeApi({"2410.00003"})
    papers, stats = fetch_metadata(["2410.00001", "2410.00002", "2410.00003"], cache, api)
    assert api.requests == [["2410.00003"]]  # the unknown 2410.00002 isn't asked again
    assert papers["2410.00002"] is None
    assert stats["from_cache"] == 2
    assert len(cache.read_text().splitlines()) == 3


def test_a_whole_batch_missing_stops_without_caching_it(tmp_path):
    cache = tmp_path / "metadata.jsonl"
    with pytest.raises(RuntimeError, match="none of 2 papers"):
        fetch_metadata(["2410.00001", "2410.00002"], cache, FakeApi(set()))
    assert not cache.exists() or cache.read_text() == ""


def test_without_an_api_the_cache_must_hold_every_paper(tmp_path):
    cache = tmp_path / "metadata.jsonl"
    fetch_metadata(["2410.00001"], cache, FakeApi({"2410.00001"}))
    cache.chmod(0o444)  # read-only: opening it for writing would fail
    papers, stats = fetch_metadata(["2410.00001"], cache, None)
    assert papers["2410.00001"]["title"] == "Title 2410.00001 part two"
    assert stats["fetched"] == 0
    with pytest.raises(SystemExit, match="1 papers aren't in the cache"):
        fetch_metadata(["2410.00001", "2410.00002"], cache, None)


def test_the_client_identifies_itself_waits_and_retries(no_sleeping):
    calls = []

    def arxiv(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, text="Rate exceeded.")
        return httpx.Response(200, content=feed({"2004.12909": "A"}))

    api = ArxivApi("me@example.org", transport=httpx.MockTransport(arxiv))
    assert parse_feed(api.fetch(["2004.12909"])) == {
        "2004.12909": {"title": "A part two", "abstract": "An abstract of A."}
    }
    assert len(calls) == 2
    assert "me@example.org" in calls[0].headers["User-Agent"]
    assert dict(calls[0].url.params) == {"id_list": "2004.12909", "max_results": "1"}
    assert 60.0 in no_sleeping  # backed off a minute after the 429


def test_the_client_waits_longer_each_time_then_gives_up(no_sleeping):
    calls = []

    def arxiv(request):
        calls.append(request)
        return httpx.Response(429, text="Rate exceeded.")

    api = ArxivApi("me@example.org", transport=httpx.MockTransport(arxiv))
    with pytest.raises(RuntimeError, match="giving up after 6 attempts"):
        api.fetch(["2004.12909"])
    assert len(calls) == 6
    # The ~5 s between requests are shorter; the backoff waits are a minute and up.
    assert [w for w in no_sleeping if w >= 60] == [60.0, 120.0, 240.0, 480.0, 960.0]


def test_cache_lines_are_plain_json(tmp_path):
    cache = tmp_path / "metadata.jsonl"
    fetch_metadata(["2410.00001"], cache, FakeApi({"2410.00001"}))
    assert json.loads(cache.read_text()) == {
        "arxiv_id": "2410.00001",
        "title": "Title 2410.00001 part two",
        "abstract": "An abstract of Title 2410.00001.",
    }


def test_a_bad_request_fails_at_once_with_arxivs_message(no_sleeping):
    # Before: 6 attempts and 31 min of waiting for an answer that can't change.
    calls = []
    error = (
        '<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>http://arxiv.org/api/errors#'
        "incorrect_id_format_for_1234</id><summary>incorrect id format for 1234</summary>"
        "</entry></feed>"
    )

    def arxiv(request):
        calls.append(request)
        return httpx.Response(400, text=error)

    api = ArxivApi("me@example.org", transport=httpx.MockTransport(arxiv))
    with pytest.raises(ValueError, match="arXiv API error: incorrect id format for 1234"):
        parse_feed(api.fetch(["1234"]))
    assert len(calls) == 1 and [w for w in no_sleeping if w >= 60] == []


def test_a_long_retry_after_is_capped(no_sleeping):
    replies = [httpx.Response(503, headers={"Retry-After": "86400"}),
               httpx.Response(200, content=feed({"2004.12909": "A"}))]  # fmt: skip
    api = ArxivApi("me@example.org", transport=httpx.MockTransport(lambda r: replies.pop(0)))
    api.fetch(["2004.12909"])
    assert max(no_sleeping) == 960.0
