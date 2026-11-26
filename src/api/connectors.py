"""Reading what a user shares in onboarding: a PDF, GitHub, Semantic Scholar or any link.

Each reader returns a Read: what the sources list shows, where it came from, and the text. Only
the text is kept (sources.py); an uploaded file is read in memory and never stored.

A link the user types makes our server open it, which could reach inside our network (SSRF): on
Cloud Run, the metadata server at 169.254.169.254 hands out the service's credentials. So fetch()
looks up the name itself, refuses any address that isn't public, connects to the address it
checked (looking it up again could give another), and checks every redirect the same way.
GitHub and Semantic Scholar are only ever called on their own API hosts, with an id we parsed.
"""

import codecs
import html.parser
import io
import ipaddress
import re
import socket
import time
from dataclasses import dataclass

import httpx
import pypdf

MAX_TEXT = 100_000  # characters kept per source (~25k tokens)
MAX_PDF_BYTES = 20 * 1024 * 1024  # 20 MB: Cloud Run accepts requests up to 32 MiB
MAX_PAGE_BYTES = 5 * 1024 * 1024  # of a web page; the rest isn't read
MAX_PDF_PAGES = 300
MAX_REDIRECTS = 5
DEADLINE = 20  # seconds for one link, redirects included
HEADERS = {"User-Agent": "Rumi/1.0 (research paper recommender; reads pages its users add)"}
README_REPOS = 10  # repositories whose README is read (the most recently pushed)
README_CHARS = 6_000
SCHOLAR_PAPERS = 40  # most recent papers read from an author page
# NAT64 addresses embed an IPv4 address in their last 32 bits (RFC 6052).
NAT64 = ipaddress.ip_network("64:ff9b::/96")


class SourceError(Exception):
    """What went wrong, in words for the user: the API answers 422 with it."""


@dataclass
class Read:
    title: str  # "cv-2026.pdf", "github.com/ada"
    detail: str  # "2 pages", "14 repositories"
    text: str
    url: str | None = None


def clean(text: str) -> str:
    """One line per paragraph, without repeated spaces or empty lines, cut at MAX_TEXT."""
    lines = (" ".join(line.split()) for line in text.splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT]


def plural(n: int, word: str, words: str = "") -> str:
    """ "1 page", "2 pages"; `words` for an irregular plural."""
    return f"{n} {word if n == 1 else words or word + 's'}"


# --- PDF ---


def read_pdf(data: bytes, name: str) -> Read:
    """The text of a PDF's pages (up to MAX_PDF_PAGES or MAX_TEXT characters)."""
    if not data.startswith(b"%PDF-"):
        raise SourceError("This file isn't a PDF.")
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise SourceError("This PDF is protected by a password.")
        pages, length = [], 0
        for page in reader.pages[:MAX_PDF_PAGES]:
            pages.append(page.extract_text() or "")
            length += len(pages[-1])
            if length > MAX_TEXT:
                break
        count = len(reader.pages)
    except SourceError:
        raise
    except Exception:  # noqa: BLE001 - a damaged PDF can fail in many ways inside pypdf
        raise SourceError("Rumi couldn't read this PDF.") from None
    text = clean("\n".join(pages))
    if not text:
        raise SourceError("This PDF has no text Rumi can read. Is it a scan?")
    return Read(title=name, detail=plural(count, "page"), text=text)


# --- GitHub (public repositories) ---

GITHUB_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")


def github_user(value: str) -> str:
    """The username in "ada", "@ada" or a github.com link."""
    value = value.strip()
    match = re.search(r"github\.com/([^/?#\s]+)", value)
    name = match.group(1) if match else value.removeprefix("@")
    if not GITHUB_NAME.fullmatch(name):
        raise SourceError("Type a GitHub username, like octocat.")
    return name


def github(value: str) -> Read:
    """A user's own public repositories: names, descriptions, topics, and the newest READMEs."""
    user = github_user(value)
    try:
        with httpx.Client(headers=HEADERS, timeout=10, trust_env=False) as http:
            response = http.get(
                f"https://api.github.com/users/{user}/repos",
                params={"type": "owner", "sort": "pushed", "per_page": 100},
                headers={"Accept": "application/vnd.github+json"},
            )
            if response.status_code == 404:
                raise SourceError(f"GitHub has no user named {user}.")
            if response.status_code in (403, 429):  # 60 requests an hour without a token
                raise SourceError("GitHub is limiting Rumi's requests. Try again in an hour.")
            response.raise_for_status()
            repos = [repo for repo in response.json() if not repo["fork"]]
            if not repos:
                raise SourceError(f"{user} has no public repositories of their own.")
            parts = []
            for i, repo in enumerate(repos):
                about = [repo["name"], repo.get("description") or ""]
                if repo.get("topics"):
                    about.append("Topics: " + ", ".join(repo["topics"]))
                parts.append(". ".join(part for part in about if part))
                if i < README_REPOS:  # raw files don't count against the API's hourly limit
                    readme = http.get(
                        f"https://raw.githubusercontent.com/{repo['full_name']}/HEAD/README.md"
                    )
                    if readme.status_code == 200:
                        parts.append(readme.text[:README_CHARS])
    except httpx.HTTPError:
        raise SourceError("Rumi couldn't reach GitHub. Try again in a minute.") from None
    return Read(
        title=f"github.com/{user}",
        detail=plural(len(repos), "repository", "repositories"),
        text=clean("\n".join(parts)),
        url=f"https://github.com/{user}",
    )


# --- Semantic Scholar (an author page) ---

SCHOLAR_API = "https://api.semanticscholar.org/graph/v1/author/"


def scholar_author(value: str) -> str:
    """The author id in a semanticscholar.org/author/... link, or a bare id."""
    match = re.search(r"semanticscholar\.org/author/(?:[^/?#\s]+/)?(\d+)", value)
    match = match or re.fullmatch(r"\s*(\d+)\s*", value)
    if not match:
        raise SourceError(
            "Paste the link of your author page, like "
            "https://www.semanticscholar.org/author/Ada-Lovelace/1234567."
        )
    return match.group(1)


def scholar(value: str) -> Read:
    """An author's papers, newest first: titles, venues and abstracts."""
    author_id = scholar_author(value)
    try:
        with httpx.Client(headers=HEADERS, timeout=15, trust_env=False) as http:
            author = http.get(SCHOLAR_API + author_id, params={"fields": "name,paperCount"})
            if author.status_code == 404:
                raise SourceError("Semantic Scholar has no author with this link.")
            if author.status_code == 429:  # the keyless pool is shared by everyone
                raise SourceError("Semantic Scholar is busy. Try again in a minute.")
            author.raise_for_status()
            papers = http.get(
                f"{SCHOLAR_API}{author_id}/papers",
                params={"fields": "title,abstract,year,venue", "limit": 100},
            )
            if papers.status_code == 429:
                raise SourceError("Semantic Scholar is busy. Try again in a minute.")
            papers.raise_for_status()
    except httpx.HTTPError:
        raise SourceError("Rumi couldn't reach Semantic Scholar. Try again in a minute.") from None
    found = sorted(papers.json().get("data", []), key=lambda p: p.get("year") or 0, reverse=True)
    if not found:
        raise SourceError("This author has no papers on Semantic Scholar yet.")
    lines = []
    for paper in found[:SCHOLAR_PAPERS]:
        where = ", ".join(str(part) for part in (paper.get("venue"), paper.get("year")) if part)
        lines.append(f"{paper['title']} ({where}). {paper.get('abstract') or ''}")
    info = author.json()
    return Read(
        title=info.get("name") or "Semantic Scholar author",
        detail=plural(info.get("paperCount") or len(found), "paper"),
        text=clean("\n".join(lines)),
        url=f"https://www.semanticscholar.org/author/{author_id}",
    )


# --- Any link ---


def is_public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Whether an address is on the public internet: not private, loopback, link-local (the
    metadata server), shared, reserved or multicast, nor an IPv6 form of such an address."""
    if address.version == 6:
        embedded = [address.ipv4_mapped, address.sixtofour, address.teredo and address.teredo[1]]
        if address in NAT64:
            embedded.append(ipaddress.IPv4Address(int(address) & 0xFFFFFFFF))
        if any(ip is not None and not is_public(ip) for ip in embedded):
            return False
    return address.is_global and not address.is_multicast


def public_address(host: str, port: int) -> str:
    """The address to connect to for this host, if every address it has is public."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError):
        raise SourceError("Rumi couldn't find this site. Check the link.") from None
    addresses = {ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos}
    if not addresses or not all(is_public(address) for address in addresses):
        raise SourceError("Rumi only opens public web pages.")
    return str(min(addresses, key=lambda address: address.version))  # IPv4 first


def fetch(url: str, limit: int) -> tuple[httpx.URL, str, bytes, str]:
    """GET a public URL: the final URL, its content type, up to `limit` bytes of it, and their
    encoding. Redirects are followed by hand, each checked like the first link."""
    deadline = time.monotonic() + DEADLINE
    with httpx.Client(headers=HEADERS, timeout=10, trust_env=False) as http:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                target = httpx.URL(url)
            except httpx.InvalidURL:
                raise SourceError("This doesn't look like a link.") from None
            if target.scheme not in ("http", "https") or not target.host or target.userinfo:
                raise SourceError("Add a link that starts with http:// or https://.")
            port = target.port or (443 if target.scheme == "https" else 80)
            if port not in (80, 443):
                raise SourceError("Rumi only opens links on the usual web ports.")
            host = target.raw_host.decode("ascii")
            request = http.build_request(
                "GET",
                target.copy_with(host=public_address(host, port)),
                headers={"Host": target.netloc.decode("ascii")},
                # TLS checks the certificate against the name, not the address we connect to.
                extensions={"sni_hostname": host} if target.scheme == "https" else {},
            )
            try:
                response = http.send(request, stream=True)
            except httpx.HTTPError:
                raise SourceError("Rumi couldn't open this link. Check it, or try later.") from None
            try:
                if response.is_redirect:
                    url = str(target.join(response.headers.get("location", "")))
                    continue
                if response.status_code >= 400:
                    raise SourceError(f"The site answered with an error ({response.status_code}).")
                body = read_body(response, limit, deadline)
            finally:
                response.close()
            return (
                target,
                response.headers.get("content-type", "").lower(),
                body,
                encoding_of(response),
            )
        raise SourceError("This link redirects too many times.")


def read_body(response: httpx.Response, limit: int, deadline: float) -> bytes:
    """Up to `limit` bytes of the body, read until the deadline."""
    body = bytearray()
    try:
        for chunk in response.iter_bytes():
            body += chunk
            if len(body) >= limit or time.monotonic() > deadline:
                break
    except httpx.HTTPError:
        raise SourceError("The site stopped answering. Try again later.") from None
    return bytes(body[:limit])


def encoding_of(response: httpx.Response) -> str:
    """The page's character set, or UTF-8 when it names none Python knows."""
    try:
        return codecs.lookup(response.charset_encoding or "utf-8").name
    except LookupError:
        return "utf-8"


class PageText(html.parser.HTMLParser):
    """A web page's title, description and visible text, without scripts, styles or menus."""

    SKIP = frozenset({"script", "style", "noscript", "svg", "template", "nav", "footer"})
    BLOCKS = frozenset({"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                        "section", "article", "blockquote", "pre", "dd", "dt", "td"})  # fmt: skip

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.description, self.parts = "", "", []
        self.skipping, self.in_title = 0, False

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skipping += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            meta = {key: value or "" for key, value in attrs}
            name, prop = meta.get("name", "").lower(), meta.get("property", "").lower()
            if name == "description" or prop == "og:description":
                self.description = self.description or meta.get("content", "")
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skipping:
            self.skipping -= 1
        elif tag == "title":
            self.in_title = False
        if tag in self.BLOCKS:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        elif not self.skipping:
            self.parts.append(data)


def link(url: str) -> Read:
    """Any public web page or PDF."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    target, content_type, body, encoding = fetch(url, MAX_PDF_BYTES)
    site = target.host.removeprefix("www.")
    if "pdf" in content_type or body.startswith(b"%PDF-"):
        name = target.path.rsplit("/", 1)[-1] or site
        pdf = read_pdf(body, name)
        return Read(title=name, detail=f"{site}, {pdf.detail}", text=pdf.text, url=url)
    if "html" in content_type:
        page = PageText()
        page.feed(body[:MAX_PAGE_BYTES].decode(encoding, errors="replace"))
        title = " ".join(page.title.split())
        text = clean("\n".join([title, page.description, "".join(page.parts)]))
    elif content_type.startswith("text/"):
        title, text = "", clean(body[:MAX_PAGE_BYTES].decode(encoding, errors="replace"))
    else:
        raise SourceError("Rumi reads web pages and PDFs only.")
    if len(text) < 20:
        raise SourceError("This page has no text Rumi can read.")
    return Read(title=title[:200] or site, detail=site, text=text, url=url)
