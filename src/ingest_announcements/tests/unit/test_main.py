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


def files(source, day=DAY):
    """The source's three files of the day, without what names the run that wrote them."""
    return [[{k: v for k, v in json.loads(line).items() if k not in ("run_id", "ingested_at")}
             for line in p(source, day).read_text().splitlines()]
            for p in (paths.items_file, paths.chunks_file, paths.figures_file)]  # fmt: skip


def manifest_labs(data, last=False):
    manifests = sorted(
        (data / "manifests/ingest_announcements").glob("*.json"), key=lambda m: m.stat().st_mtime_ns
    )  # run ids of one second don't sort
    assert last or len(manifests) == 1
    return json.loads(manifests[-1].read_text())["params"]["labs"]


def test_a_day_of_labs(data):
    site, typist = web_of_labs(), Typist()
    failed = main.run_day(DAY, site.web(), count, [FEED, OWNERS, SITEMAP, QUIET], classifier=typist)
    assert failed == []

    [model] = items("alpha")
    assert model.item_id == "alpha:new-model" and model.kind == "announcement"
    assert model.text.startswith("A new open model. It matches")  # the feed's summary
    assert model.details.type == "research" and model.published_at == NOON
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
                                              "seconds": 0}  # fmt: skip
    assert labs["beta"]["guide"] == 1
    assert labs["gamma"]["category"] == 1 and labs["gamma"]["not a post"] == 1
    assert model_x.details.type == "release"  # its category, not Gemini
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
    def iid(lab, path):
        return main.item_id(lab, f"https://{lab.sites[0]}{path}")

    assert iid(OWNERS, "/blog/own-post") == "beta:own-post"
    assert iid(OWNERS, "/blog/org/post") == "beta:org.post"
    assert iid(FEED, "/customers/x") == "alpha:customers.x"
    assert iid(FEED, "/blog/one/post") != iid(FEED, "/blog/two/post")
    assert iid(FEED, "/blog/a.b") != iid(FEED, "/blog/a/b")  # a dot gets a hash
    assert iid(FEED, "/blog/a b") != iid(FEED, "/blog/a-b")
    assert iid(FEED, "/blog/a b").startswith("alpha:a-b-")
    assert iid(FEED, "/blog/./") is None
    assert iid(FEED, "/blog/x?page=2") == iid(FEED, "/blog/x")  # the query is not part of it
    long = iid(FEED, "/blog/" + "x" * 300)
    assert len(long) == main.MAX_ID and long != iid(FEED, "/blog/" + "x" * 301)


def test_a_site_that_refuses_us_fails_the_lab(data):
    site = web_of_labs()
    site.pages["https://alpha.example.test/blog/new-model"] = (403, "no")
    assert main.run_day(DAY, site.web(), count, [FEED, QUIET], classifier=Typist()) == ["alpha"]


def test_gemini_leaves_out_stories(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://alpha.example.test/blog/a-story", "title": "A customer story",
         "date": NOON},
        {"url": "https://alpha.example.test/blog/new-model", "title": "A new model", "date": NOON},
    ])  # fmt: skip
    site.pages["https://alpha.example.test/blog/a-story"] = page("X")
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == []
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]
    assert "https://alpha.example.test/blog/a-story" not in site.asked  # no page fetched
    assert manifest_labs(data)["alpha"]["Gemini: customer_story"] == 1


def test_a_post_gemini_cannot_type_fails_its_lab_which_keeps_its_files(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED, QUIET], classifier=Typist())
    before = files("alpha")
    (paths.raw_dir("alpha", DAY) / "gemini.jsonl").unlink()  # nothing saved to fall back on
    failed = main.run_day(DAY, web_of_labs().web(), count, [FEED, QUIET],
                          classifier=Typist(down=True))  # fmt: skip
    assert failed == ["alpha"]
    assert files("alpha") == before  # not replaced with an empty day
    assert manifest_labs(data, last=True)["alpha"]["Gemini unavailable"] == 1


def test_a_rerun_reuses_gemini_s_answers_and_writes_the_same_day(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    before, gemini_down = files("alpha"), Typist(down=True)
    assert main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=gemini_down) == []
    assert files("alpha") == before and gemini_down.asked == []


def test_an_error_page_for_a_feed_fails_the_lab_and_is_not_saved(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED, SITEMAP], classifier=Typist())
    before = files("alpha"), files("gamma")
    for lab in ("alpha", "gamma"):  # a new run in a fresh place: nothing saved
        for saved in paths.raw_dir(lab, DAY).glob("*.xml"):
            saved.unlink()
    site = web_of_labs()
    site.pages[FEED.url] = site.pages[SITEMAP.url] = "<html><p>Service unavailable</p></html>"
    failed = main.run_day(DAY, site.web(), count, [FEED, SITEMAP], classifier=Typist())
    assert failed == ["alpha", "gamma"]
    assert (files("alpha"), files("gamma")) == before
    assert not (paths.raw_dir("alpha", DAY) / "feed.xml").exists()


def test_a_rerun_after_posts_left_the_feed_reads_the_saved_feed(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    before, feed = files("alpha"), (paths.raw_dir("alpha", DAY) / "feed.xml").read_bytes()
    site = web_of_labs()
    site.pages[FEED.url] = rss([])  # the posts rolled off the live feed
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == []
    assert files("alpha") == before
    assert (paths.raw_dir("alpha", DAY) / "feed.xml").read_bytes() == feed
    assert FEED.url not in site.asked


def test_the_same_address_twice_in_a_feed_is_one_item(data):
    site = web_of_labs()
    post = {"url": "https://alpha.example.test/blog/new-model", "title": "A new model",
            "date": NOON}  # fmt: skip
    site.pages[FEED.url] = rss([post, post])
    main.run_day(DAY, site.web(), count, [FEED], classifier=Typist())
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]
    assert manifest_labs(data)["alpha"]["repeated"] == 1


def test_a_post_from_the_window_before_is_kept(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([{"url": "https://alpha.example.test/blog/new-model",
                                 "title": "A new model",
                                 "date": datetime(2026, 12, 1, 12, tzinfo=UTC)}])  # fmt: skip
    main.run_day(DAY, site.web(), count, [FEED], classifier=Typist())
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]  # the day before: no file


def test_a_rerun_of_an_older_day_leaves_a_later_day_s_items(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    main.run_day(date(2026, 12, 1), web_of_labs().web(), count, [FEED], classifier=Typist())
    site = web_of_labs()  # 12/01 again, with the post dated in its window this time
    site.pages[FEED.url] = rss([{"url": "https://alpha.example.test/blog/new-model",
                                 "title": "A new model",
                                 "date": datetime(2026, 12, 1, 6, tzinfo=UTC)}])  # fmt: skip
    for saved in paths.raw_dir("alpha", date(2026, 12, 1)).glob("*.xml"):
        saved.unlink()
    main.run_day(date(2026, 12, 1), site.web(), count, [FEED], classifier=Typist())
    assert items("alpha", date(2026, 12, 1)) == []
    assert manifest_labs(data, last=True)["alpha"]["shown the day after"] == 1


@pytest.mark.parametrize("paragraphs, kept", [(3, False), (4, True)])  # 450 and 600 characters
def test_a_post_needs_500_characters(data, paragraphs, kept):
    site = web_of_labs()
    site.pages["https://alpha.example.test/blog/new-model"] = page("A new model", paragraphs,
                                                                   headings=())  # fmt: skip
    main.run_day(DAY, site.web(), count, [FEED], classifier=Typist())
    assert bool(items("alpha")) is kept


def test_gemini_reads_the_feed_s_summary_never_the_post(data):
    site, typist = web_of_labs(), Typist()
    site.pages[OWNERS.url] = rss([{"url": "https://beta.example.test/blog/a-release",
                                   "title": "A release", "date": NOON,
                                   "description": "Its own summary.", "body": page("A release")}])  # fmt: skip
    main.run_day(DAY, site.web(), count, [OWNERS], classifier=typist)
    assert typist.asked == [("A release", "Its own summary.")]
    assert items("beta")


def test_only_the_lab_s_own_https_addresses_are_read(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://elsewhere.example.test/blog/x", "title": "Elsewhere", "date": NOON},
        {"url": "http://alpha.example.test/blog/plain-http", "title": "Plain", "date": NOON},
        {"url": "https://alpha.example.test/blog/moved", "title": "Moved", "date": NOON},
        {"url": "https://alpha.example.test/blog/new-model", "title": "A new model", "date": NOON},
    ])  # fmt: skip
    site.pages["https://alpha.example.test/blog/moved"] = (
        301,
        "",
        {"location": "http://10.0.0.1/"},
    )
    site.pages[OWNERS.url] = rss([{"url": "javascript:alert(1)", "title": "A release",
                                   "date": NOON, "body": page("A release")}])  # fmt: skip
    main.run_day(DAY, site.web(), count, [FEED, OWNERS], classifier=Typist())
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"] and items("beta") == []
    labs = manifest_labs(data)
    assert labs["alpha"]["other site"] == 3 and labs["beta"]["other site"] == 1
    assert not any("elsewhere" in url or "10.0.0.1" in url for url in site.asked)


def test_an_address_without_a_path_is_skipped(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://alpha.example.test/blog/./", "title": "Dot", "date": NOON},
        {"url": "https://alpha.example.test/blog/new-model", "title": "A new model", "date": NOON},
    ])  # fmt: skip
    main.run_day(DAY, site.web(), count, [FEED], classifier=Typist())
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]
    assert manifest_labs(data)["alpha"]["no id"] == 1


def test_a_lab_that_is_off_is_not_read(data):
    site = web_of_labs()
    off = Lab("alpha", FEED.url, on=False)
    assert main.run_day(DAY, site.web(), count, [off], classifier=Typist()) == []
    assert site.asked == [] and not paths.items_file("alpha", DAY).exists()


def test_a_post_gemini_never_types_is_left_out_and_its_lab_written(data, caplog):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://alpha.example.test/blog/mute", "title": "A mute post", "date": NOON},
        {"url": "https://alpha.example.test/blog/new-model", "title": "A new model", "date": NOON},
    ])  # fmt: skip
    site.pages["https://alpha.example.test/blog/mute"] = page("X")
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == []
    assert [i.item_id for i in items("alpha")] == ["alpha:new-model"]
    assert manifest_labs(data)["alpha"]["Gemini: no answer"] == 1
    assert "https://alpha.example.test/blog/mute" in caplog.text
    saved = (paths.raw_dir("alpha", DAY) / "gemini.jsonl").read_text()
    assert '"type": "other"' in saved and "KeyError" in saved
    before, gemini = files("alpha"), Typist()
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=gemini) == []  # a re-run
    assert files("alpha") == before and gemini.asked == []


def test_a_post_without_a_type_when_gemini_typed_nothing_fails_the_lab(data):
    site = web_of_labs()
    site.pages[FEED.url] = rss([
        {"url": "https://alpha.example.test/blog/mute", "title": "A mute post", "date": NOON},
    ])  # fmt: skip
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == ["alpha"]
    assert not paths.items_file("alpha", DAY).exists()


def test_saved_answers_are_tied_to_the_prompt(data, monkeypatch):
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    monkeypatch.setattr(main.classify, "PROMPT_ID", "a-new-prompt")
    gemini = Typist()
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=gemini)
    assert ("A new model", items("alpha")[0].text) in gemini.asked  # asked again
    assert len(gemini.asked) == 3  # with the thin page and the gone one, which it also typed


def test_a_rerun_never_shrinks_a_loaded_day_unless_asked(data):
    main.run_day(DAY, web_of_labs().web(), count, [FEED], classifier=Typist())
    before = files("alpha")
    for saved in paths.raw_dir("alpha", DAY).glob("*.xml"):  # a fresh place, nothing saved
        saved.unlink()
    site = web_of_labs()
    site.pages[FEED.url] = rss([])  # a valid feed, but empty
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist()) == ["alpha"]
    assert files("alpha") == before
    for saved in paths.raw_dir("alpha", DAY).glob("*.xml"):
        saved.unlink()
    assert main.run_day(DAY, site.web(), count, [FEED], classifier=Typist(),
                        allow_shrink=True) == []  # fmt: skip
    assert items("alpha") == []


def test_a_day_after_a_gap_runs_with_a_warning_and_passes_its_flag(data, monkeypatch, caplog):
    monkeypatch.setenv("RUMI_DAY", "2026-12-03")
    ran = []
    monkeypatch.setattr(main, "run_day", lambda day, allow_shrink: ran.append(allow_shrink) or [])
    folder = data / "manifests" / "ingest_announcements"
    folder.mkdir(parents=True)
    (folder / "cut.json").write_text('{"params": {"day": "2026-12-02"')  # cut short: as if missing
    assert main.main([]) == 0 and "2026-12-02 has no manifest" in caplog.text
    caplog.clear()
    (folder / "x.json").write_text(json.dumps({"params": {"day": "2026-12-02"}}))
    assert main.main(["--allow-shrink"]) == 0 and "no manifest" not in caplog.text
    assert ran == [False, True]
    monkeypatch.setattr(main, "run_day", lambda day, allow_shrink: ["alpha"])
    assert main.main([]) == 1  # a lab failed
