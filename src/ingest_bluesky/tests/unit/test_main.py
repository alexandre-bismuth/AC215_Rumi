"""Whole runs of 2026-10-12 against a fake Bluesky: the day, then reading kept posts again."""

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
    "2610.00001": "Folding Sparse Lattices: Fast, Exact Tiling of Small Graphs",
    "2610.00002": "Counting Moss Spores without Microscopes",
}
A, B = "https://arxiv.org/abs/2610.00001", "https://arxiv.org/abs/2610.00002"

POSTS = [
    post(1, f"Met the first author this week, the tiling bound is lovely {A}"),
    post(2, "Our new preprint! Spores can be counted from a phone photo.", facets=[B], likes=13),
    post(
        3,
        f"A. Author: {TITLES['2610.00001']} {A}",
        handle="listing-bot.example.test",
        author_labels=["bot"],
    ),
    post(4, f"Wow\n{A}"),  # a bare link
    post(5, f"Thoughts on this one: {B}", author_labels=["!no-unauthenticated"]),
    post(6, "Unrelated, but a great read https://arxiv.org/abs/2610.99999"),
]


@pytest.fixture
def papers(tmp_path, monkeypatch):
    """Two papers, ingested three days before the posts: still matched."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    now = datetime.now(UTC)
    details = PaperDetails(
        authors=["A. Author"],
        categories=["cs.XX"],
        primary_category="cs.XX",
        version=1,
        updated_at=now,
        fulltext_format=None,
        license=None,
    )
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
                details=details,
                run_id="r",
            )
            for i, t in TITLES.items()
        ],
    )
    return tmp_path


def fake_bluesky(calls=None, posts=POSTS, shown=None):
    accounts = {
        p["author"]["did"]: profile(p["author"]["did"], p["author"]["handle"]) for p in posts
    }
    return api(
        lambda params: (200, {"posts": posts, "hitsTotal": len(posts)}),
        accounts,
        calls,
        posts=lambda asked: (200, {"posts": [p for p in (shown or []) if p["uri"] in asked]}),
    )


def day_items(data, day=DAY):
    return read_jsonl(data / f"normalized/items/bluesky/{day}.jsonl", Item)


def day_links(data, day=DAY):
    return read_jsonl(data / f"derived/links/bluesky/{day}.jsonl", ItemLink)


def test_a_run_keeps_the_comments_on_our_papers(papers):
    calls = []
    main.run_day(DAY, client=fake_bluesky(calls))
    assert [params["q"] for method, params in calls if method.endswith("searchPosts")] == [
        "2610.00001 | 2610.00002"
    ]

    items = day_items(papers)
    # Kept: a person's comment, an author announcing their paper. Left out: a labelled bot, a
    # bare link, an account hiding from logged-out readers, a paper that isn't ours.
    assert [i.item_id for i in items] == [
        "bluesky:plc-author1-3mxpost1",
        "bluesky:plc-author2-3mxpost2",
    ]
    assert items[1].text.startswith("Our new preprint!") and items[1].details.points == 13
    assert all(i.kind == "post" and i.source == "bluesky" and i.title == "" for i in items)

    assert [(lk.src_item, lk.dst_item, lk.method) for lk in day_links(papers)] == [
        ("bluesky:plc-author1-3mxpost1", "arxiv:2610.00001", "url"),
        ("bluesky:plc-author2-3mxpost2", "arxiv:2610.00002", "url"),
    ]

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
    assert [i.item_id for i in day_items(papers)] == [i.item_id for i in items]


def test_refresh_asks_again_and_forgets_the_old_answers(papers):
    main.run_day(DAY, client=fake_bluesky())
    old = papers / "raw/bluesky/2026-10-12/searchPosts_old.json"
    old.write_text("{}")
    calls = []
    main.run_day(DAY, client=fake_bluesky(calls, posts=POSTS[:1]), refresh=True)
    assert not old.exists() and any(m.endswith("searchPosts") for m, _ in calls)
    assert [i.item_id for i in day_items(papers)] == ["bluesky:plc-author1-3mxpost1"]


def test_a_post_that_does_not_fit_is_left_out_not_fatal(papers, caplog):
    odd = post(7, f"An odd one, but well argued and worth reading {A}")
    odd["record"]["createdAt"] = "not a date"
    main.run_day(DAY, client=fake_bluesky(posts=[*POSTS[:2], odd]))
    assert len(day_items(papers)) == 2 and "doesn't fit an Item" in caplog.text


def test_a_refusal_writes_nothing(papers):
    with pytest.raises(Refused):
        main.run_day(DAY, client=api(lambda params: (403, {})))
    assert not (papers / "normalized/items/bluesky").exists()


def test_no_papers_writes_nothing(tmp_path, monkeypatch):
    """A wrong data folder must not write an empty day: load_posts would erase it."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    with pytest.raises(FileNotFoundError):
        main.run_day(DAY, client=NoNetwork())
    assert not (tmp_path / "normalized/items/bluesky").exists()


def test_recheck_removes_deleted_posts_and_updates_likes(papers):
    main.run_day(DAY, client=fake_bluesky())  # keeps posts 1 and 2 on 10/12
    still = POSTS[1] | {"likeCount": 40, "replyCount": 6}  # post 1 was deleted since
    rewritten = main.recheck(date(2026, 10, 14), client=fake_bluesky(shown=[still]))

    assert rewritten == [DAY]
    (item,) = day_items(papers)
    assert item.item_id == "bluesky:plc-author2-3mxpost2" and item.details.points == 40
    assert item.details.comments == 6
    assert [lk.src_item for lk in day_links(papers)] == [item.item_id]


def test_recheck_removes_a_post_now_hidden(papers):
    main.run_day(DAY, client=fake_bluesky())
    hiding = [p | {"author": p["author"] | {"labels": [{"val": "!no-unauthenticated"}]}}
              for p in POSTS[:2]]  # fmt: skip
    main.recheck(date(2026, 10, 13), client=fake_bluesky(shown=hiding))
    assert day_items(papers) == []


def test_recheck_changes_nothing_when_bluesky_fails(papers):
    main.run_day(DAY, client=fake_bluesky())
    before = (papers / "normalized/items/bluesky/2026-10-12.jsonl").read_text()
    with pytest.raises(Refused):
        main.recheck(date(2026, 10, 13), client=api(posts=lambda asked: (403, {})))
    broken = api(posts=lambda asked: (200, {"cursor": "x"}))  # no "posts": not an answer
    with pytest.raises(KeyError):
        main.recheck(date(2026, 10, 13), client=broken, refresh=True)
    assert (papers / "normalized/items/bluesky/2026-10-12.jsonl").read_text() == before


def test_recheck_looks_back_only_paper_days(papers):
    main.run_day(DAY, client=fake_bluesky())
    assert main.recheck(date(2026, 11, 30), client=NoNetwork()) == []


def keep_many(papers, n):
    """n kept posts on 10/12, each a person's comment."""
    many = [
        post(10 + k, f"Comment number {k} on the tiling bound, nicely argued {A}") for k in range(n)
    ]
    main.run_day(DAY, client=fake_bluesky(posts=many))
    assert len(day_items(papers)) == n
    return many


def test_recheck_removes_a_few_as_usual(papers):
    many = keep_many(papers, 10)
    main.recheck(date(2026, 10, 13), client=fake_bluesky(shown=many[:5]))  # 5 of 10: at the bound
    assert len(day_items(papers)) == 5


def test_recheck_refuses_to_remove_too_many_at_once(papers):
    keep_many(papers, 10)
    before = (papers / "normalized/items/bluesky/2026-10-12.jsonl").read_text()
    with pytest.raises(RuntimeError, match="remove 10 of 10"):
        main.recheck(date(2026, 10, 13), client=fake_bluesky(shown=[]))  # {"posts": []}
    assert (papers / "normalized/items/bluesky/2026-10-12.jsonl").read_text() == before
    params = [
        json.loads(m.read_text())["params"] for m in papers.glob("manifests/ingest_bluesky/*")
    ]
    assert {"asked": 10, "removed": 10}.items() <= next(p for p in params if "recheck" in p).items()


def test_recheck_removes_many_when_allowed(papers):
    keep_many(papers, 10)
    main.recheck(date(2026, 10, 13), client=fake_bluesky(shown=[]), allow_removals=True)
    assert day_items(papers) == []
