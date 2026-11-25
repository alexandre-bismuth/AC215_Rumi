"""Whole runs with every raw file already on disk, so they make no request."""

import json
import shutil
from datetime import date
from pathlib import Path

import main
import pytest
from rumi_common.jsonl import read_jsonl
from rumi_common.schemas import Item

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def saved_day(tmp_path, monkeypatch):
    """What an earlier run saved for 2026-10-09: the listing page and both papers' HTML."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ARXIV_CONTACT_EMAIL", "test@example.edu")

    def no_network(self, url, params=None):
        raise AssertionError(f"unexpected request to {url}")

    monkeypatch.setattr(main.ArxivClient, "get", no_network)
    raw = tmp_path / "raw" / "arxiv" / "2026-10-09"
    (raw / "listing").mkdir(parents=True)
    shutil.copy(FIXTURES / "listing.xml", raw / "listing" / "cs.CL_00000.xml")
    (raw / "html").mkdir()
    for arxiv_id in ["2610.13912", "2610.13910"]:
        shutil.copy(FIXTURES / "page.html", raw / "html" / f"{arxiv_id}.html")
    return tmp_path


def test_a_run_from_saved_files_writes_items_and_a_manifest(saved_day):
    main.run_day(date(2026, 10, 9), ["cs.CL"])

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912", "arxiv:2610.13910"]
    assert all(i.details.fulltext_format == "html" for i in items)
    assert all(i.details.license == "CC BY 4.0" for i in items)
    (manifest,) = saved_day.glob("manifests/ingest_papers/*.json")
    outputs = [o["path"] for o in json.loads(manifest.read_text())["outputs"]]
    assert outputs == ["raw/arxiv/2026-10-09", "normalized/items/arxiv/2026-10-09.jsonl"]
    assert all(i.run_id == manifest.stem for i in items)


def test_max_papers_keeps_the_newest(saved_day):
    main.run_day(date(2026, 10, 9), ["cs.CL"], max_papers=1)

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13912"]  # the listing's first (newest)


def test_max_papers_keeps_the_newest_across_categories(saved_day):
    """The cut is made on all categories together, not on the first category's listing."""
    # A cs.LG listing whose first paper (18:10) is newer than both cs.CL papers (17:50).
    listing = (FIXTURES / "listing.xml").read_text()
    for old, new in [
        ('term="cs.CL"', 'term="cs.LG"'),
        ("2610.13912", "2610.13999"),
        ("17:50:30Z", "18:10:00Z"),
        ("2610.13910", "2610.13998"),
        ("17:50:03Z", "16:00:00Z"),
    ]:
        listing = listing.replace(old, new)
    raw = saved_day / "raw" / "arxiv" / "2026-10-09"
    (raw / "listing" / "cs.LG_00000.xml").write_text(listing)
    shutil.copy(FIXTURES / "page.html", raw / "html" / "2610.13999.html")

    main.run_day(date(2026, 10, 9), ["cs.CL", "cs.LG"], max_papers=2)

    items = read_jsonl(saved_day / "normalized/items/arxiv/2026-10-09.jsonl", Item)
    assert [i.item_id for i in items] == ["arxiv:2610.13999", "arxiv:2610.13912"]
