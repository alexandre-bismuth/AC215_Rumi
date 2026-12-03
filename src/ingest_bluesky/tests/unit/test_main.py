"""A whole run of 2026-10-12 against a fake Bluesky, then again from what it saved."""

import json
from datetime import UTC, date, datetime

import main
import pytest
from bluesky_client import Refused
from fake import NoNetwork, api, post, profile
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.schemas import Item, ItemLink, PaperDetails

DAY = date(2026, 10, 12)
TITLES = {
    "2610.00001": "Next-Concept Modeling: Fast, Parallel Coarse-to-Fine Text Generation",
    "2610.00002": "Long-Context Retrieval without Positional Embeddings",
}

POSTS = [
    post(1, "Met the first author this week, brilliant work https://arxiv.org/abs/2610.00001"),
    post(
        2,
        "Our new preprint! We show positional embeddings are not needed for long context.",
        facets=["https://arxiv.org/abs/2610.00002"],
        likes=13,
    ),
    post(
        3,
        f"A. Author: {TITLES['2610.00001']} https://arxiv.org/abs/2610.00001",
        handle="cscl-bot.example.test",
        author_labels=["bot"],
    ),
    post(4, "NCM\narxiv.org/abs/2610.00001"),  # a bare link
    post(
        5, "Thoughts on this one: arxiv.org/abs/2610.00002", author_labels=["!no-unauthenticated"]
    ),
    post(6, "Unrelated, but 2610.99999 is a great read https://arxiv.org/abs/2610.99999"),
]


@pytest.fixture
def papers(tmp_path, monkeypatch):
    """Two papers, ingested three days before the posts: still matched."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    now = datetime.now(UTC)
    write_jsonl(
        tmp_path / "normalized/items/arxiv/2026-10-09.jsonl",
        [
            Item(
                item_id=f"arxiv:{i}",
                kind="paper",
                source="arxiv",
                title=t,
                text="",
                url=f"https://arxiv.org/abs/{i}",
                published_at=now,
                ingested_at=now,
                details=PaperDetails(
                    authors=["A. Author"],
                    categories=["cs.CL"],
                    primary_category="cs.CL",
                    version=1,
                    updated_at=now,
                    fulltext_format=None,
                    license=None,
                ),
                run_id="r",
            )
            for i, t in TITLES.items()
        ],
    )
    return tmp_path


def fake_bluesky(calls=None):
    profiles = {
        p["author"]["did"]: profile(p["author"]["did"], p["author"]["handle"]) for p in POSTS
    }
    return api(lambda params: (200, {"posts": POSTS, "hitsTotal": len(POSTS)}), profiles, calls)


def test_a_run_keeps_the_comments_on_our_papers(papers):
    calls = []
    main.run_day(DAY, client=fake_bluesky(calls))
    assert [params["q"] for method, params in calls if method.endswith("searchPosts")] == [
        "2610.00001 | 2610.00002"
    ]

    items = read_jsonl(papers / "normalized/items/bluesky/2026-10-12.jsonl", Item)
    # Kept: a person's comment, an author announcing their paper. Left out: a labelled bot, a
    # bare link, an account hiding from logged-out readers, a paper that isn't ours.
    assert [i.item_id for i in items] == [
        "bluesky:plc-author1-3mxpost1",
        "bluesky:plc-author2-3mxpost2",
    ]
    assert items[1].text.startswith("Our new preprint!") and items[1].details.points == 13
    assert all(i.kind == "post" and i.source == "bluesky" and i.title == "" for i in items)

    links = read_jsonl(papers / "derived/links/bluesky/2026-10-12.jsonl", ItemLink)
    assert [(lk.src_item, lk.dst_item, lk.method) for lk in links] == [
        ("bluesky:plc-author1-3mxpost1", "arxiv:2610.00001", "url"),
        ("bluesky:plc-author2-3mxpost2", "arxiv:2610.00002", "url"),
    ]
    assert all(lk.relation == "discusses" for lk in links)

    (manifest_file,) = papers.glob("manifests/ingest_bluesky/*.json")
    manifest = json.loads(manifest_file.read_text())
    assert [i["path"] for i in manifest["inputs"]] == ["normalized/items/arxiv/2026-10-09.jsonl"]
    assert [o["path"] for o in manifest["outputs"]] == [
        "raw/bluesky/2026-10-12",
        "normalized/items/bluesky/2026-10-12.jsonl",
        "derived/links/bluesky/2026-10-12.jsonl",
    ]

    # A re-run reads what was saved: the same posts, no request.
    main.run_day(DAY, client=NoNetwork())
    again = read_jsonl(papers / "normalized/items/bluesky/2026-10-12.jsonl", Item)
    assert [i.item_id for i in again] == [i.item_id for i in items]


def test_a_refusal_writes_nothing(papers):
    with pytest.raises(Refused):
        main.run_day(DAY, client=api(lambda params: (403, {})))
    assert not (papers / "normalized/items/bluesky").exists()


def test_a_day_with_no_papers_asks_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    main.run_day(DAY, client=NoNetwork())
    assert read_jsonl(tmp_path / "normalized/items/bluesky/2026-10-12.jsonl", Item) == []
