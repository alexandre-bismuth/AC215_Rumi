"""A made-up web of labs: feeds, a sitemap and pages shaped like the real ones, served by a fake
transport. No real lab's post: every address is under example.test."""

from email.utils import format_datetime

import httpx
from web import Web

PARAGRAPH = (
    "We trained a small model on a new public dataset and it now matches much larger ones on "
    "three reasoning benchmarks, at a tenth of the cost."
)


def page(title: str, paragraphs: int = 6, headings: tuple[str, ...] = ("Results",),
         extra: str = "", meta: str = "") -> str:  # fmt: skip
    """A post page: a menu, the article (title, paragraphs under headings), related posts."""
    body = "".join(f"<p>({n}) {PARAGRAPH}</p>" for n in range(paragraphs))
    sections = "".join(f"<h2>{h}</h2><p>[{h}] {PARAGRAPH}</p>" for h in headings)
    return (
        f"<html><head>{meta}</head><body><nav><a href='/'>Home</a></nav>"
        f"<main><article><h1>{title}</h1>{body}{sections}{extra}</article>"
        f"<section><h2>Keep reading</h2><p>{'Another post about something else. ' * 4}</p>"
        f"</section></main><footer>© a lab</footer></body></html>"
    )


def rss(items: list[dict]) -> str:
    """An RSS 2.0 feed. Each item: url, title, date (datetime), and optional categories,
    description and body (content:encoded)."""
    out = []
    for item in items:
        cats = "".join(f"<category>{c}</category>" for c in item.get("categories", []))
        desc, body = item.get("description"), item.get("body")
        desc = f"<description><![CDATA[{desc}]]></description>" if desc else ""
        body = f"<content:encoded><![CDATA[{body}]]></content:encoded>" if body else ""
        out.append(
            f"<item><title>{item['title']}</title><link>{item['url']}</link>"
            f"<pubDate>{format_datetime(item['date'])}</pubDate>{cats}{desc}{body}</item>"
        )
    return (
        '<?xml version="1.0"?><rss version="2.0" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>'
        + "".join(out)
        + "</channel></rss>"
    )


def sitemap(urls: list[tuple[str, str]]) -> str:
    rows = "".join(f"<url><loc>{u}</loc><lastmod>{m}</lastmod></url>" for u, m in urls)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>'


class Site:
    """Answers by address: {url: body | (status, body) | (status, body, headers)}; robots files
    default to allow all."""

    def __init__(self, pages: dict):
        self.pages = pages
        self.asked: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.asked.append(url)
        answer = self.pages.get(url)
        if answer is None and url.endswith("/robots.txt"):
            return httpx.Response(404)
        if answer is None:
            return httpx.Response(404)
        status, body, headers = (
            (*answer, {})[:3] if isinstance(answer, tuple) else (200, answer, {})
        )
        if isinstance(body, Exception):
            raise body
        content = body.encode() if isinstance(body, str) else body
        return httpx.Response(status, content=content, headers=headers)

    def web(self, sleeps: list | None = None) -> Web:
        record = sleeps.append if sleeps is not None else (lambda seconds: None)
        return Web(transport=httpx.MockTransport(self.handler), sleep=record)


def count(text: str) -> int:
    """A stand-in for the embedding model's tokenizer: one token per word."""
    return len(text.split())


class Typist:
    """A stand-in for Gemini: a title with "story" in it is a customer story; "mute" in a title
    gets no type; "down" in a title, or a Typist made down, fails."""

    def __init__(self, down: bool = False):
        self.calls, self.seconds, self.tokens = 0, 0.0, {"input": 0, "output": 0, "thinking": 0}
        self.failures, self.down = 0, down
        self.asked: list[tuple[str, str]] = []

    def type_of(self, title: str, summary: str) -> str:
        from classify import Unavailable

        self.asked.append((title, summary))
        if "mute" in title.lower():  # answers, but never with a type
            from classify import NoAnswer

            self.failures += 1
            raise NoAnswer("no type in Gemini's answer: KeyError")
        if self.down or "down" in title.lower():
            self.failures += 1
            raise Unavailable("Gemini failed: ServiceUnavailable")
        self.calls += 1
        return "customer_story" if "story" in title.lower() else "research"
