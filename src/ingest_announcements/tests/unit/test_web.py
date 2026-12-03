import json

import httpx
import pytest
from fake import Site
from web import USER_AGENT, Disallowed, Gone, Unreachable, Web, raw_name

URL = "https://lab.example.test/blog/post"


def test_an_answer_is_saved_unchanged_and_read_back_on_a_rerun(tmp_path):
    site = Site({URL: "<html>post</html>"})
    web = site.web()
    saved = tmp_path / "pages" / raw_name(URL, ".html")
    assert web.get(URL, saved) == b"<html>post</html>"
    assert saved.read_bytes() == b"<html>post</html>"
    assert json.loads((saved.parent / "fetched.jsonl").read_text())["url"] == URL
    assert web.get(URL, saved) == b"<html>post</html>"
    assert site.asked.count(URL) == 1  # the saved answer, not a second request
    web.get(URL, saved, refresh=True)
    assert site.asked.count(URL) == 2


def test_robots_is_obeyed_and_its_crawl_delay_waited(tmp_path):
    robots = "User-agent: *\nCrawl-delay: 10\nDisallow: /private/\n"
    site = Site({"https://lab.example.test/robots.txt": robots, URL: "a",
                 "https://lab.example.test/blog/other": "b"})  # fmt: skip
    sleeps = []
    web = site.web(sleeps)
    with pytest.raises(Disallowed):
        web.get("https://lab.example.test/private/x", tmp_path / "x")
    web.get(URL, tmp_path / "a")
    web.get("https://lab.example.test/blog/other", tmp_path / "b")
    assert "https://lab.example.test/private/x" not in site.asked
    assert any(9 < s <= 10 for s in sleeps)  # 10 s between two requests to the site


def test_server_errors_are_retried_then_the_site_is_unreachable(tmp_path):
    answers = iter([503, 200])

    def flaky(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(next(answers), content=b"ok")

    web = Web(transport=httpx.MockTransport(flaky), sleep=lambda s: None)
    assert web.get(URL, tmp_path / "a") == b"ok"
    down = Site({URL: (503, "down")}).web()
    with pytest.raises(Unreachable):
        down.get(URL, tmp_path / "b")
    broken = Site({URL: (200, httpx.ConnectError("refused"))}).web()
    with pytest.raises(Unreachable):
        broken.get(URL, tmp_path / "c")
    assert not (tmp_path / "b").exists() and not (tmp_path / "c").exists()


def test_a_refusal_is_a_failure_not_a_missing_page(tmp_path):
    with pytest.raises(Unreachable):
        Site({URL: (403, "no")}).web().get(URL, tmp_path / "a")


def test_a_missing_page_is_gone_and_the_reader_names_itself(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.headers["User-Agent"])
        return httpx.Response(404)

    with pytest.raises(Gone):
        Web(transport=httpx.MockTransport(handler), sleep=lambda s: None).get(URL, tmp_path / "a")
    assert set(seen) == {USER_AGENT}


def test_raw_names_are_safe_and_distinct():
    a, b = (
        raw_name("https://x.test/a/post?x=1", ".html"),
        raw_name("https://x.test/b/post", ".html"),
    )
    assert a.startswith("post-") and a.endswith(".html") and a != b
