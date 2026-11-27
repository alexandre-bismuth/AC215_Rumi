"""Reading what a user shares in onboarding: a file, Semantic Scholar or any link. The accounts
read through OAuth (GitHub, Notion, Slack) are in connect.py and its connect_*.py modules.

Each reader returns a Read: what the sources list shows, where it came from, and the text. Only
the text is kept (sources.py); an uploaded file is read in memory and never stored.

A link the user types makes our server open it, which could reach inside our network (SSRF): on
Cloud Run, the metadata server at 169.254.169.254 hands out the service's credentials. So fetch()
looks up the name itself, refuses any address that isn't public, connects to the address it
checked (looking it up again could give another), and checks every redirect the same way.
Semantic Scholar is only ever called on its own API host, with an id we parsed.
"""

import codecs
import html.parser
import io
import ipaddress
import re
import socket
import threading
import time
import zipfile
from dataclasses import dataclass
from xml.parsers import expat

import httpx
import pypdf
import pypdf.generic

MAX_TEXT = 100_000  # characters kept per source (~25k tokens)
MAX_FILE_BYTES = 20 * 1024 * 1024  # 20 MB: Cloud Run accepts requests up to 32 MiB
MAX_XML_BYTES = 10 * 1024 * 1024  # unzipped, of the parts read from a Word or PowerPoint file
MAX_PARAGRAPHS = 100_000  # read from one; empty ones count too, so a flood of them stops early
MAX_PAGE_BYTES = 5 * 1024 * 1024  # of a web page; the rest isn't read
MAX_PDF_PAGES = 300
PDF_SECONDS = 10  # of reading one PDF: a crafted one can make every page slow to read
# pypdf unpacks a compressed stream up to 75 MB; a page's text never needs that much.
PDF_STREAM_BYTES = 10 * 1024 * 1024
MAX_REDIRECTS = 5
DEADLINE = 20  # seconds for one link, redirects included
HEADERS = {"User-Agent": "Rumi/1.0 (research paper recommender; reads pages its users add)"}
SCHOLAR_PAPERS = 40  # most recent papers read from an author page
SCHOLAR_MATCHES = 8  # authors shown for a name
# NAT64 addresses embed an IPv4 address in their last 32 bits (RFC 6052).
NAT64 = ipaddress.ip_network("64:ff9b::/96")
# So do the old IPv4-compatible addresses ("::7f00:1" is 127.0.0.1).
IPV4_COMPATIBLE = ipaddress.ip_network("::/96")
# Links read at once, across all users: a slow site holds a worker thread for its whole read,
# and the API has one instance, so links mustn't take every thread.
LINKS_AT_ONCE = threading.BoundedSemaphore(4)


class SourceError(Exception):
    """What went wrong, in words for the user: the API answers 422 with it."""


class NothingPicked(SourceError):
    """A connected account shared nothing Rumi can read (no page, no message)."""


@dataclass
class Read:
    title: str  # "cv-2026.pdf", "github.com/ada"
    detail: str  # "2 pages", "14 repositories"
    text: str
    url: str | None = None


def clean(text: str) -> str:
    """One line per paragraph, without repeated spaces or empty lines, cut at MAX_TEXT. Only the
    start is split into lines: four times MAX_TEXT leaves room for the spaces taken out."""
    lines = (" ".join(line.split()) for line in text[: 4 * MAX_TEXT].splitlines())
    return "\n".join(line for line in lines if line)[:MAX_TEXT]


def plural(n: int, word: str, words: str = "") -> str:
    """ "1 page", "2,000 pages"; `words` for an irregular plural."""
    return f"{n:,} {word if n == 1 else words or word + 's'}"


# --- Files ---

# What a file can be, by its name's extension. Its bytes say what it really is (read_file).
TEXT_TYPES = (".txt", ".md", ".markdown", ".tex", ".rst", ".html", ".htm")
OFFICE_TYPES = (".docx", ".pptx", ".odt", ".odp")
FILE_TYPES = (".pdf", *OFFICE_TYPES, *TEXT_TYPES)
UNREADABLE = ("Rumi reads PDF, Word (.docx), PowerPoint (.pptx), OpenDocument, text, Markdown, "
              "LaTeX and HTML files.")  # fmt: skip


def read_file(data: bytes, name: str) -> Read:
    """The text of an uploaded file. A PDF or a zipped Office file is known by its bytes, whatever
    its name; anything else must be named as text and look like it."""
    extension = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if data.startswith(b"%PDF-"):
        return read_pdf(data, name)
    if data.startswith(b"PK\x03\x04"):
        return read_office(data, name)
    if extension in (".doc", ".ppt", ".rtf"):
        raise SourceError(f"Rumi can't read {extension} files. Save it as a PDF or .docx first.")
    utf16 = data[:2] in (b"\xff\xfe", b"\xfe\xff")  # a byte-order mark: UTF-16 (Windows)
    if extension not in TEXT_TYPES or (not utf16 and b"\x00" in data[:8192]):  # binary
        raise SourceError(UNREADABLE)
    head = data[:MAX_PAGE_BYTES]  # 5 MB: far more than MAX_TEXT, whatever the encoding
    raw = head.decode("utf-16" if utf16 else "utf-8-sig", errors="replace")
    if extension in (".html", ".htm"):
        page = PageText()
        page.feed(raw)
        raw = "\n".join([page.title, page.description, "".join(page.parts)])
    text = clean(raw)
    if not text:
        raise SourceError("This file is empty.")
    return Read(title=name, detail=plural(len(text.split()), "word"), text=text)


# --- PDF ---


def read_pdf(data: bytes, name: str) -> Read:
    """The text of a PDF's pages (up to MAX_PDF_PAGES, MAX_TEXT characters or PDF_SECONDS). A page
    drawn by the same content as one already read is skipped: a crafted PDF could point every page
    at one huge stream, read again for each."""
    if not data.startswith(b"%PDF-"):
        raise SourceError("This file isn't a PDF.")
    with pypdf.apply_configuration(zlib_maximum_output_length=PDF_STREAM_BYTES):
        return read_pdf_pages(data, name, time.monotonic() + PDF_SECONDS)


def read_pdf_pages(data: bytes, name: str, deadline: float) -> Read:
    try:
        reader = pypdf.PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise SourceError("This PDF is protected by a password.")
        pages, length, seen = [], 0, set()
        for page in reader.pages[:MAX_PDF_PAGES]:
            contents = content_ids(page)
            if contents and contents in seen:
                continue
            seen.add(contents)
            pages.append(page.extract_text() or "")
            length += len(pages[-1])
            if length > MAX_TEXT or time.monotonic() > deadline:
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


def content_ids(page) -> tuple:
    """Which objects draw a page (its /Contents), or () if they have no ids."""
    contents = page.raw_get("/Contents") if "/Contents" in page else None
    parts = contents if isinstance(contents, list) else [contents]
    return tuple(
        (part.idnum, part.generation)
        for part in parts
        if isinstance(part, pypdf.generic.IndirectObject)
    )


# Word, PowerPoint and OpenDocument files are zips of XML. Only the parts with the text are read:
# a Word document's body, each slide in order, an OpenDocument's content.
OFFICE_PARTS = {
    "word/document.xml": re.compile(r"word/document\.xml"),
    "ppt/presentation.xml": re.compile(r"ppt/slides/slide(\d+)\.xml"),
    "content.xml": re.compile(r"content\.xml"),
}


def read_office(data: bytes, name: str) -> Read:
    """The paragraphs of a .docx, .pptx, .odt or .odp file, read as they are unzipped. The
    unzipped size is counted as it is read (a zip can claim any size), and reading stops once
    there is MAX_TEXT of text or MAX_PARAGRAPHS paragraphs."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            kind = next((key for key in OFFICE_PARTS if key in names), None)
            if kind is None:
                raise SourceError(UNREADABLE)
            pattern = OFFICE_PARTS[kind]
            parts = sorted(
                (n for n in names if pattern.fullmatch(n)),
                key=lambda n: int(pattern.fullmatch(n).groups()[0]) if pattern.groups else 0,
            )
            reader, budget = Paragraphs(), MAX_XML_BYTES
            try:
                for part in parts:
                    parser = reader.parser()
                    with archive.open(part) as file:
                        while chunk := file.read(65_536):
                            budget -= len(chunk)
                            if budget < 0:
                                raise SourceError("This file is too big to read.")
                            parser.Parse(chunk, False)
                    parser.Parse(b"", True)
            except Paragraphs.Enough:
                pass
    except (zipfile.BadZipFile, expat.ExpatError, KeyError, ValueError):
        raise SourceError("Rumi couldn't read this file. Is it damaged?") from None
    text = clean("\n".join(reader.lines))
    if not text:
        raise SourceError("This file has no text Rumi can read.")
    slides = kind == "ppt/presentation.xml"
    detail = plural(len(parts), "slide") if slides else plural(len(text.split()), "word")
    return Read(title=name, detail=detail, text=text)


class Paragraphs:
    """The text of each paragraph (<w:p>, <a:p>, <text:p>, <text:h>), in order, from XML parsed
    as it streams in (expat, no tree: memory stays at the text kept). A paragraph inside another,
    such as an OpenDocument note, goes with the outer one.

    A DOCTYPE or an entity declaration is refused by the parser itself, whatever the part's
    encoding, so no entity is ever defined, let alone expanded (billion laughs)."""

    class Enough(Exception):
        """MAX_TEXT of text, or MAX_PARAGRAPHS paragraphs: the rest isn't read."""

    def __init__(self):
        self.lines, self.current, self.depth, self.length, self.count = [], [], 0, 0, 0

    def parser(self) -> expat.XMLParserType:
        """A parser for one part (each is a document of its own)."""
        parser = expat.ParserCreate()
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        parser.StartDoctypeDeclHandler = self.refuse
        parser.EntityDeclHandler = self.refuse
        parser.StartElementHandler = self.start
        parser.EndElementHandler = self.end
        parser.CharacterDataHandler = self.text
        return parser

    @staticmethod
    def refuse(*args):
        raise SourceError(UNREADABLE)

    @staticmethod
    def paragraph(tag: str) -> bool:
        return tag.rsplit(":", 1)[-1] in ("p", "h")

    def start(self, tag, attributes):
        if self.paragraph(tag):
            self.depth += 1

    def text(self, data):
        if self.depth:
            self.current.append(data)

    def end(self, tag):
        if not self.paragraph(tag) or not self.depth:
            return
        self.depth -= 1
        if self.depth:
            return
        line, self.current = "".join(self.current), []
        if line.strip():
            self.lines.append(line)
            self.length += len(line)
        self.count += 1
        if self.length > MAX_TEXT or self.count >= MAX_PARAGRAPHS:
            raise self.Enough


# --- Semantic Scholar (an author, found by name) ---

SCHOLAR_API = "https://api.semanticscholar.org/graph/v1/author/"
AUTHOR_FIELDS = "name,affiliations,paperCount,hIndex"


def scholar_link(value: str) -> str | None:
    """The author id in a semanticscholar.org/author/... link, or a bare id; None for a name."""
    match = re.search(r"semanticscholar\.org/author/(?:[^/?#\s]+/)?(\d+)", value)
    match = match or re.fullmatch(r"\s*(\d+)\s*", value)
    return match.group(1) if match else None


def scholar_get(http: httpx.Client, path: str, **params) -> dict:
    """One call to the author API; its errors in words for the user."""
    response = http.get(SCHOLAR_API + path, params=params)
    if response.status_code == 404:
        raise SourceError("Semantic Scholar has no author with this link.")
    if response.status_code == 429:  # the keyless pool is shared by everyone
        raise SourceError("Semantic Scholar is busy. Try again in a minute.")
    response.raise_for_status()
    return response.json()


def scholar_search(value: str) -> list[dict]:
    """The authors matching a name (or the one a pasted link names), for the user to pick
    themselves: name, affiliations, how many papers, h-index. The most papers first: a name's
    main profile has most of them, and Semantic Scholar's own order often puts it lower."""
    author_id = scholar_link(value)
    query = " ".join(value.replace("-", " ").split())  # the search finds nothing with hyphens
    try:
        with httpx.Client(headers=HEADERS, timeout=15, trust_env=False) as http:
            if author_id:
                found = [scholar_get(http, author_id, fields=AUTHOR_FIELDS)]
            else:
                found = scholar_get(http, "search", query=query, fields=AUTHOR_FIELDS,
                                    limit=SCHOLAR_MATCHES).get("data", [])  # fmt: skip
    except httpx.HTTPError:
        raise SourceError("Rumi couldn't reach Semantic Scholar. Try again in a minute.") from None
    found.sort(key=lambda a: a.get("paperCount") or 0, reverse=True)
    return [
        {"id": a["authorId"], "name": a.get("name") or "", "affiliations": a.get("affiliations")
         or [], "papers": a.get("paperCount") or 0, "h_index": a.get("hIndex") or 0}
        for a in found
    ]  # fmt: skip


def scholar(author_id: str) -> Read:
    """The papers of the author the user picked, newest first: titles, venues and abstracts."""
    if not re.fullmatch(r"\d{1,20}", author_id):
        raise SourceError("Pick yourself in the list.")
    try:
        with httpx.Client(headers=HEADERS, timeout=15, trust_env=False) as http:
            info = scholar_get(http, author_id, fields="name,paperCount")
            papers = scholar_get(http, f"{author_id}/papers", fields="title,abstract,year,venue",
                                 limit=100)  # fmt: skip
    except httpx.HTTPError:
        raise SourceError("Rumi couldn't reach Semantic Scholar. Try again in a minute.") from None
    found = sorted(papers.get("data", []), key=lambda p: p.get("year") or 0, reverse=True)
    if not found:
        raise SourceError("This author has no papers on Semantic Scholar yet.")
    lines = []
    for paper in found[:SCHOLAR_PAPERS]:
        where = ", ".join(str(part) for part in (paper.get("venue"), paper.get("year")) if part)
        lines.append(f"{paper['title']} ({where}). {paper.get('abstract') or ''}")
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
        if address in NAT64 or address in IPV4_COMPATIBLE:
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
    encoding. Redirects are followed by hand, each checked like the first link. At most
    LINKS_AT_ONCE links are read at a time."""
    if not LINKS_AT_ONCE.acquire(timeout=5):
        raise SourceError("Rumi is reading many links right now. Try again in a minute.")
    try:
        return fetch_now(url, limit)
    finally:
        LINKS_AT_ONCE.release()


def fetch_now(url: str, limit: int) -> tuple[httpx.URL, str, bytes, str]:
    deadline = time.monotonic() + DEADLINE
    with httpx.Client(headers=HEADERS, timeout=10, trust_env=False) as http:
        for _ in range(MAX_REDIRECTS + 1):
            if time.monotonic() > deadline:
                raise SourceError("This site is too slow to answer. Try again later.")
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
    target, content_type, body, encoding = fetch(url, MAX_FILE_BYTES)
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
