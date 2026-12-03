"""A whole run of 2026-10-09 from a saved API page and a saved papers file: no network."""

import json
import shutil
from datetime import date
from pathlib import Path

import main
import pytest
from rumi_common.jsonl import read_jsonl
from rumi_common.schemas import Item, ItemLink

FIXTURES = Path(__file__).parent.parent / "fixtures"
DAY = date(2026, 10, 9)
DAY_START = 1791504000  # 2026-10-09 00:00 UTC


class NoNetwork:
    def get(self, params):
        raise AssertionError("unexpected request")

    def close(self):
        pass


@pytest.fixture
def saved_day(tmp_path, monkeypatch):
    """What earlier runs saved: three papers of 10/09, and HN's answer for that day."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    papers = tmp_path / "normalized/items/arxiv/2026-10-08.jsonl"  # a day before: still matched
    papers.parent.mkdir(parents=True)
    shutil.copy(FIXTURES / "papers.jsonl", papers)
    raw = tmp_path / "raw/hn/2026-10-09"
    raw.mkdir(parents=True)
    shutil.copy(
        FIXTURES / "stories_day.json", raw / f"stories_{DAY_START}_{DAY_START + 86400}.json"
    )
    return tmp_path


def test_a_run_keeps_the_stories_about_papers(saved_day):
    main.run_day(DAY, client=NoNetwork())

    items = read_jsonl(saved_day / "normalized/items/hn/2026-10-09.jsonl", Item)
    # Kept: our paper by URL (3 points), a popular Hugging Face paper not ours (25 points), our
    # paper by title (4 points), our paper by id in an Ask HN text. Dropped: a paper not ours
    # with 2 points, an unrelated story with 500 points, a 3-word title that only looks alike.
    assert [i.item_id for i in items] == [
        "hn:45000001",
        "hn:45000002",
        "hn:45000004",
        "hn:45000005",
    ]
    ask = items[3]
    assert ask.url == ask.details.discussion_url == "https://news.ycombinator.com/item?id=45000005"
    assert ask.text == "See  this , arXiv:2610.00002 & friends."
    assert items[1].details.points == 25 and items[1].details.comments == 9
    assert all(i.kind == "post" and i.source == "hn" for i in items)

    links = read_jsonl(saved_day / "derived/links/hn/2026-10-09.jsonl", ItemLink)
    assert [(lk.src_item, lk.dst_item, lk.method) for lk in links] == [
        ("hn:45000001", "arxiv:2610.00001", "url"),
        ("hn:45000002", "arxiv:2610.17697", "url"),
        ("hn:45000004", "arxiv:2610.00002", "title"),
        ("hn:45000005", "arxiv:2610.00002", "id_in_text"),
    ]
    assert all(lk.relation == "discusses" for lk in links)


def test_the_manifest_lists_inputs_and_outputs(saved_day):
    main.run_day(DAY, client=NoNetwork())

    (manifest_file,) = saved_day.glob("manifests/ingest_hn/*.json")
    manifest = json.loads(manifest_file.read_text())
    assert [i["path"] for i in manifest["inputs"]] == ["normalized/items/arxiv/2026-10-08.jsonl"]
    assert [o["path"] for o in manifest["outputs"]] == [
        "raw/hn/2026-10-09",
        "normalized/items/hn/2026-10-09.jsonl",
        "derived/links/hn/2026-10-09.jsonl",
    ]
    assert manifest["params"] == {"day": "2026-10-09", "min_points": 10, "paper_days": 7}
    items = read_jsonl(saved_day / "normalized/items/hn/2026-10-09.jsonl", Item)
    assert all(i.run_id == manifest_file.stem for i in items)


def test_papers_older_than_the_window_are_not_matched(saved_day):
    old = saved_day / "normalized/items/arxiv/2026-10-01.jsonl"  # 8 days before
    (saved_day / "normalized/items/arxiv/2026-10-08.jsonl").rename(old)
    main.run_day(DAY, client=NoNetwork())
    items = read_jsonl(saved_day / "normalized/items/hn/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["hn:45000002"]  # only the popular one is left


def test_an_edition_reads_the_stories_of_its_window(saved_day, monkeypatch):
    """With RUMI_DAY_KIND=edition, 8:00 am to 8:00 am Eastern: another saved page."""
    monkeypatch.setenv("RUMI_DAY_KIND", "edition")
    asked = []

    class Recorder(NoNetwork):
        def get(self, params):
            asked.append(params["numericFilters"])
            return {"nbHits": 0, "hits": []}

    main.run_day(DAY, client=Recorder())
    # 2026-10-08 8:00 am EDT to 2026-10-09 8:00 am EDT
    assert asked == ["created_at_i>=1791460800,created_at_i<1791547200"]
