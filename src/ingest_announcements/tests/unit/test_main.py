import json
from datetime import UTC, date, datetime

import main
import pytest
from fake import Site, Typist, count, page, rss, sitemap
from labs import Lab
from rumi_common import paths
from rumi_common.jsonl import read_jsonl
from rumi_common.schemas import Chunk, Item

DAY = date(2026, 12, 2)
NOON = datetime(2026, 12, 2, 12, 0, tzinfo=UTC)
FEED = Lab("alpha", "https://alpha.example.test/feed.xml", drop_paths=("/customers/",),
           id_root="/blog/")  # fmt: skip
OWNERS = Lab("beta", "https://beta.example.test/feed.xml", body_in_feed=True, id_root="/blog/")
SITEMAP = Lab("gamma", "https://gamma.example.test/sitemap.xml", sitemap_paths=("/news/",),
              drop_paths=("/news/team/",), keep_categories=frozenset({"Models"}),
              id_root="/news/", ask_model=False,
              type_by_category=(("Models", "release"),))  # fmt: skip
QUIET = Lab("delta", "https://delta.example.test/feed.xml")


def gamma_page(title, published, category="Models"):
    meta = (
        f'<meta property="og:title" content="{title}"/>'
        f'<meta property="article:published_time" content="{published}"/>'
    )
    return page(title, meta=meta, extra=f"<dl><dt>Category</dt><dd>{category}</dd></dl>")


def web_of_labs():
    return Site({
        FEED.url: rss([
            {"url": "https://alpha.example.test/blog/new-model", "title": "A new model",
             "date": NOON, "description": "A new open model. It matches models ten times its size, at a tenth of their cost."},
            {"url": "https://alpha.example.test/customers/acme", "title": "Acme uses it",
             "date": NOON},
            {"url": "https://alpha.example.test/blog/thin", "title": "Thin", "date": NOON},
            {"url": "https://alpha.example.test/blog/gone", "title": "Gone", "date": NOON},
            {"url": "https://alpha.example.test/blog/old", "title": "Old",
             "date": datetime(2026, 11, 20, tzinfo=UTC)},
        ]),
        "https://alpha.example.test/blog/new-model": page("A new model"),
        "https://alpha.example.test/blog/thin": "<html><p>Loading…</p></html>",
        OWNERS.url: rss([
            {"url": "https://beta.example.test/blog/someorg/a-release", "title": "A release",
             "date": NOON, "body": page("A release")},
            {"url": "https://beta.example.test/blog/how-to-x", "title": "How to fine-tune",
             "date": NOON, "body": page("How to")},
        ]),
        SITEMAP.url: sitemap([
            ("https://gamma.example.test/news/model-x", "2026-12-02T03:00:00Z"),
            ("https://gamma.example.test/news/deal", "2026-12-02T03:00:00Z"),
            ("https://gamma.example.test/news/last-year", "2026-12-02T03:00:00Z"),
            ("https://gamma.example.test/news/models", "2026-12-02T03:00:00Z"),
            ("https://gamma.example.test/news/untouched", "2026-10-01T00:00:00Z"),
            ("https://gamma.example.test/careers", "2026-12-02T03:00:00Z"),
            ("https://gamma.example.test/news/team/someone", "2026-12-02T03:00:00Z"),
        ]),
        "https://gamma.example.test/news/model-x": gamma_page("Model X", "2026-12-02T00:00:00Z"),
        "https://gamma.example.test/news/deal": gamma_page("A deal", "2026-12-02T00:00:00Z",
                                                            "Partnerships"),
        "https://gamma.example.test/news/last-year": gamma_page("Old", "2025-07-24T00:00:00Z"),
        "https://gamma.example.test/news/models": page("Models"),  # a list of posts: no date
        QUIET.url: rss([]),
    })  # fmt: skip


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("RUMI_DAY_KIND", raising=False)
    return tmp_path


def items(source, day=DAY):
    return read_jsonl(paths.items_file(source, day), Item)


def test_a_day_of_labs(data):
    site, typist = web_of_labs(), Typist()
    failed = main.run_day(DAY, site.web(), count, [FEED, OWNERS, SITEMAP, QUIET], classifier=typist)
    assert failed == []

    [model] = items("alpha")
    assert model.item_id == "alpha:new-model" and model.kind == "announcement"
    assert model.text.startswith("A new open model. It matches")  # the feed's summary
    assert model.details is None and model.published_at == NOON
    chunks = read_jsonl(paths.chunks_file("alpha", DAY), Chunk)
    assert chunks and all(c.item_id == model.item_id and c.section_path for c in chunks)
    assert {tuple(c.section_path) for c in chunks} == {("A new model",), ("Results",)}
    assert paths.figures_file("alpha", DAY).read_text() == ""

    [release] = items("beta")  # the guide is left out; the body came from the feed
    assert release.item_id == "beta:someorg.a-release"
    assert release.text.startswith("(0) We trained a small model")
    assert "https://beta.example.test/blog/someorg/a-release" not in site.asked

    [model_x] = items("gamma")
    assert model_x.item_id == "gamma:model-x" and model_x.title == "Model X"
    assert "https://gamma.example.test/news/untouched" not in site.asked  # unchanged since
    assert "https://gamma.example.test/careers" not in site.asked  # not a post's address
    assert "https://gamma.example.test/news/team/someone" not in site.asked  # left out first

    for kind in ("normalized/items", "derived/chunks", "derived/figures"):
        assert (data / kind / "delta" / "2026-12-02.jsonl").read_text() == ""  # empty, not failed

    assert (data / "raw/alpha/2026-12-02/feed.xml").exists()
    [manifest] = (data / "manifests/ingest_announcements").glob("*.json")
    labs = json.loads(manifest.read_text())["params"]["labs"]
    assert labs["alpha"] | {"seconds": 0} == {"seen": 4, "kept": 1, "path": 1, "gone": 1,
                                              "under 500 characters": 1, "chunks": len(chunks),
                                              "seconds": 0,
                                              "types": {"alpha:new-model": "research"}}  # fmt: skip
    assert labs["beta"]["guide"] == 1
    assert labs["gamma"]["category"] == 1 and labs["gamma"]["not a post"] == 1
    assert labs["gamma"]["types"] == {"gamma:model-x": "release"}  # its category, not Gemini
    asked = [title for title, _ in typist.asked]
    assert "Model X" not in asked and "Acme uses it" not in asked  # Gemini only after the rules
    assert ("A new model", model.text) in typist.asked  # the title and the feed's summary only
    assert json.loads(manifest.read_text())["params"]["gemini"]["calls"] == typist.calls


def test_a_failed_lab_writes_nothing_keeps_its_old_files_and_fails_the_step(data):
    old = paths.items_file("alpha", DAY)
    old.parent.mkdir(parents=True)
    old.write_text("kept from an earlier run\n")
    site = web_of_labs()
    site.pages["https://alpha.example.test/blog/new-model"] = (503, "down")
    failed = main.run_day(DAY, site.web(), count, [FEED, QUIET], classifier=Typist())
    assert failed == ["alpha"]
    assert old.read_text() == "kept from an earlier run\n"
    assert not paths.chunks_file("alpha", DAY).exists()
    assert paths.items_file("delta", DAY).exists()  # the others are written


def test_a_lab_whose_feed_is_down_or_disallowed_fails(data):
    site = web_of_labs()
    site.pages[FEED.url] = (500, "down")
    site.pages["https://delta.example.test/robots.txt"] = "User-agent: *\nDisallow: /\n"
    del site.pages[OWNERS.url]  # 404
    site.pages[SITEMAP.url] = "<urlset><url><loc>https://gamma.example.test/news/x</loc>"
    site.pages[SITEMAP.url] += "<lastmod>yesterday</lastmod></url></urlset>"  # read, never fetched
    assert main.run_day(DAY, site.web(), count, [FEED, QUIET, OWNERS, SITEMAP], classifier=Typist()) == [
        "alpha", "delta", "beta"]  # fmt: skip
    assert items("gamma") == []


def test_a_lab_our_code_cannot_read_fails_alone(data, monkeypatch):
    site = web_of_labs()
    monkeypatch.setattr(main.feeds, "rss_entries", lambda xml: 1 / 0)
    assert main.run_day(DAY, site.web(), count, [FEED, SITEMAP], classifier=Typist()) == ["alpha"]
    assert [i.item_id for i in items("gamma")] == ["gamma:model-x"]


def test_what_the_day_before_showed_is_not_shown_again(data):
    main.run_day(date(2026, 12, 1), web_of_labs().web(), count, [FEED], classifier=Typist())
    assert [i.item_id for i in items("alpha", date(2026, 12, 1))] == []  # noon of 12/02: later
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]
    main.run_day(date(2026, 12, 3), web_of_labs().web(), count, [FEED], classifier=Typist())
    assert items("alpha", date(2026, 12, 3)) == []  # in its lookback, but shown on 12/02


def test_item_ids_are_unique_safe_and_short():
    assert main.item_id(FEED, "https://alpha.example.test/blog/a b(c)/") == "alpha:a-b-c-"
    assert main.item_id(OWNERS, "https://beta.example.test/blog/own-post") == "beta:own-post"
    assert main.item_id(OWNERS, "https://beta.example.test/blog/org/post") == "beta:org.post"
    assert main.item_id(FEED, "https://alpha.example.test/blog/one/post") != main.item_id(
        FEED, "https://alpha.example.test/blog/two/post")  # fmt: skip
    assert main.item_id(FEED, "https://alpha.example.test/customers/x") == "alpha:customers.x"
    assert main.item_id(FEED, "https://alpha.example.test/blog/.hidden") == "alpha:hidden"
    long = main.item_id(FEED, "https://alpha.example.test/blog/" + "x" * 300)
    assert len(long) == main.MAX_ID
    assert long != main.item_id(FEED, "https://alpha.example.test/blog/" + "x" * 301)


def test_a_site_that_refuses_us_fails_the_lab(data):
    site = web_of_labs()
    site.pages["https://alpha.example.test/blog/new-model"] = (403, "no")
    assert main.run_day(DAY, site.web(), count, [FEED, QUIET], classifier=Typist()) == ["alpha"]


def test_gemini_leaves_out_stories_and_a_failure_fails_the_step(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://alpha.example.test/blog/a-story", "title": "A customer story",
         "date": NOON},
        {"url": "https://alpha.example.test/blog/down", "title": "Gemini is down", "date": NOON},
        {"url": "https://alpha.example.test/blog/new-model", "title": "A new model", "date": NOON},
    ])  # fmt: skip
    for slug in ("a-story", "down"):
        site.pages[f"https://alpha.example.test/blog/{slug}"] = page("X")
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == ["alpha: Gemini"]
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]  # the others are written
    assert "https://alpha.example.test/blog/a-story" not in site.asked  # no page fetched
    [manifest] = (data / "manifests/ingest_announcements").glob("*.json")
    counts = json.loads(manifest.read_text())["params"]["labs"]["alpha"]
    assert counts["Gemini: customer_story"] == 1 and counts["Gemini unavailable"] == 1


def test_a_lab_that_is_off_is_not_read(data):
    site = web_of_labs()
    off = Lab("alpha", FEED.url, on=False)
    assert main.run_day(DAY, site.web(), count, [off], classifier=Typist()) == []
    assert site.asked == [] and not paths.items_file("alpha", DAY).exists()
