import json

import httpx
import pytest
import web as web_module
from fake import Site
from web import USER_AGENT, Disallowed, Gone, Offsite, TooLarge, Unreachable, Web, raw_name

URL = "https://lab.example.test/blog/post"
HOSTS = ("lab.example.test",)


def test_an_answer_is_saved_unchanged_and_never_replaced(tmp_path):
    site = Site({URL: "<html>post</html>"})
    web = site.web()
    saved = tmp_path / "pages" / raw_name(URL, ".html")
    assert web.get(URL, saved, HOSTS) == b"<html>post</html>"
    assert saved.read_bytes() == b"<html>post</html>"
    assert json.loads((saved.parent / "fetched.jsonl").read_text())["url"] == URL
    site.pages[URL] = "<html>changed</html>"
    assert web.get(URL, saved, HOSTS) == b"<html>post</html>"  # the saved answer
    assert site.asked.count(URL) == 1


def test_an_answer_that_is_not_what_was_expected_is_not_saved(tmp_path):
    site = Site({URL: "<html>error</html>"})
    with pytest.raises(Unreachable):
        site.web().get(URL, tmp_path / "feed.xml", HOSTS, valid=lambda content: b"<rss" in content)
    assert not (tmp_path / "feed.xml").exists()


def test_robots_is_obeyed_and_its_crawl_delay_waited(tmp_path):
    robots = "User-agent: *\nCrawl-delay: 10\nDisallow: /private/\n"
    site = Site({"https://lab.example.test/robots.txt": robots, URL: "a",
                 "https://lab.example.test/blog/other": "b"})  # fmt: skip
    sleeps = []
    web = site.web(sleeps)
    with pytest.raises(Disallowed):
        web.get("https://lab.example.test/private/x", tmp_path / "x", HOSTS)
    web.get(URL, tmp_path / "a", HOSTS)
    web.get("https://lab.example.test/blog/other", tmp_path / "b", HOSTS)
    assert "https://lab.example.test/private/x" not in site.asked
    assert any(9 < s <= 10 for s in sleeps)  # 10 s between two requests to the site


def test_a_crawl_delay_we_cannot_honour_fails(tmp_path):
    site = Site({"https://lab.example.test/robots.txt": "User-agent: *\nCrawl-delay: 120\n",
                 URL: "a"})  # fmt: skip
    with pytest.raises(Unreachable, match="120 s"):
        site.web().get(URL, tmp_path / "a", HOSTS)


def test_only_https_on_the_lab_s_hosts_even_after_a_redirect(tmp_path):
    site = Site({
        URL: (301, "", {"location": "/blog/post/"}),
        URL + "/": (302, "", {"location": "http://10.0.0.1/"}),
        "https://lab.example.test/robots.txt": "User-agent: *\nDisallow: /blog/hidden\n",
        "https://lab.example.test/blog/moved": (301, "", {"location": "/blog/hidden"}),
        "https://lab.example.test/blog/a": (301, "", {"location": "/blog/b"}),
        "https://lab.example.test/blog/b": "the post",
    })  # fmt: skip
    web = site.web()
    for address in (URL, "https://other.example.test/x", "http://lab.example.test/blog/a",
                    "javascript:alert(1)"):  # fmt: skip
        with pytest.raises(Offsite):
            web.get(address, tmp_path / "x", HOSTS)
    with pytest.raises(Disallowed):  # robots, on where the redirect leads
        web.get("https://lab.example.test/blog/moved", tmp_path / "x", HOSTS)
    assert web.get("https://lab.example.test/blog/a", tmp_path / "a", HOSTS) == b"the post"
    assert not any("10.0.0.1" in url or "hidden" in url for url in site.asked)
    assert not (tmp_path / "x").exists()


def test_too_many_redirects_and_too_large_answers(tmp_path, monkeypatch):
    loop = Site({URL: (301, "", {"location": URL})})
    with pytest.raises(Unreachable, match="redirects"):
        loop.web().get(URL, tmp_path / "a", HOSTS)
    monkeypatch.setattr(web_module, "MAX_BYTES", 10)
    with pytest.raises(TooLarge):
        Site({URL: "x" * 11}).web().get(URL, tmp_path / "b", HOSTS)


def test_server_errors_are_retried_then_the_site_is_unreachable(tmp_path):
    answers = iter([503, 200])

    def flaky(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(next(answers), content=b"ok")

    web = Web(transport=httpx.MockTransport(flaky), sleep=lambda s: None)
    assert web.get(URL, tmp_path / "a", HOSTS) == b"ok"
    down = Site({URL: (503, "down", {"Retry-After": "2"})}).web()
    with pytest.raises(Unreachable):
        down.get(URL, tmp_path / "b", HOSTS)
    broken = Site({URL: (200, httpx.ConnectError("refused"))}).web()
    with pytest.raises(Unreachable):
        broken.get(URL, tmp_path / "c", HOSTS)
    assert not (tmp_path / "b").exists() and not (tmp_path / "c").exists()


def test_a_refusal_is_a_failure_not_a_missing_page(tmp_path):
    with pytest.raises(Unreachable):
        Site({URL: (403, "no")}).web().get(URL, tmp_path / "a", HOSTS)


def test_a_missing_page_is_gone_and_the_reader_names_itself(tmp_path):
    seen = []

    def handler(request):
        seen.append(request.headers["User-Agent"])
        return httpx.Response(404)

    with pytest.raises(Gone):
        Web(transport=httpx.MockTransport(handler), sleep=lambda s: None).get(
            URL, tmp_path / "a", HOSTS
        )
    assert set(seen) == {USER_AGENT}


def test_raw_names_are_safe_and_distinct():
    a, b = (
        raw_name("https://x.test/a/post?x=1", ".html"),
        raw_name("https://x.test/b/post", ".html"),
    )
    assert a.startswith("post-") and a.endswith(".html") and a != b


def test_a_robots_file_redirected_off_its_host_or_off_https_fails(tmp_path):
    for target in ("https://169.254.169.254/latest/", "http://lab.example.test/robots.txt"):
        site = Site({"https://lab.example.test/robots.txt": (301, "", {"location": target}),
                     URL: "a"})  # fmt: skip
        with pytest.raises(Unreachable, match="robots"):
            site.web().get(URL, tmp_path / "a", HOSTS)
        assert target not in site.asked


def test_an_address_with_a_user_or_password_is_not_read(tmp_path):
    for address in ("https://:pw@lab.example.test/blog/post", "https://u@lab.example.test/x"):
        with pytest.raises(Offsite):
            Site({}).web().get(address, tmp_path / "a", HOSTS)


def test_an_answer_slower_than_the_limit_fails(tmp_path, monkeypatch):
    monkeypatch.setattr(web_module, "MAX_SECONDS", -1)  # every answer is already too slow
    with pytest.raises(Unreachable):
        Site({URL: "a"}).web().get(URL, tmp_path / "a", HOSTS)


def test_one_host_in_two_cases_shares_one_timer(tmp_path):
    sleeps = []
    web = Site({URL: "a", "https://lab.example.test/blog/b": "b"}).web(sleeps)  # httpx lowers it
    web.get(URL, tmp_path / "a", HOSTS)
    web.get("https://LAB.example.test/blog/b", tmp_path / "b", HOSTS)
    assert len([s for s in sleeps if s > 0.5]) == 2  # robots, a, b: each waited for the one before
