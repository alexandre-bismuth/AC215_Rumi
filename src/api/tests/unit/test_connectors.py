"""The connectors (connectors.py): reading PDFs and pages, GitHub and Semantic Scholar, and the
checks that keep a user's link from reaching our own network (SSRF).

No test goes on the internet: name lookups and HTTP answers are stubbed.
"""

import functools
import io
import ipaddress
import socket
import types
import zipfile

import connectors
import httpx
import pytest


def make_pdf(text: str, pages: int = 1) -> bytes:
    """A PDF whose pages all show `text`, drawn by one shared content stream, written by hand
    (pypdf reads PDFs, it doesn't lay out text)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    kids = b" ".join(b"%d 0 R" % (5 + n) for n in range(pages))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, pages),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ] + [
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 3 0 R "
            b"/Resources << /Font << /F1 4 0 R >> >> >>"
        )
    ] * pages
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(pdf)


@pytest.fixture
def web(monkeypatch):
    """Stubs the network: `web.dns` maps names to addresses, `web.pages` URLs to answers.
    Returns the requests sent, so tests can see where they went."""

    web = types.SimpleNamespace(dns={}, pages={}, sent=[])

    def getaddrinfo(host, port, *args, **kwargs):
        if host not in web.dns:
            raise socket.gaierror("unknown")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in web.dns[host]]

    def handler(request: httpx.Request) -> httpx.Response:
        web.sent.append(request)
        key = f"{request.url.scheme}://{request.headers['host']}{request.url.raw_path.decode()}"
        return web.pages.get(key, httpx.Response(404))

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(
        connectors.httpx, "Client",
        functools.partial(httpx.Client, transport=httpx.MockTransport(handler)),
    )  # fmt: skip
    return web


# --- Which addresses are public ---


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",
        "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1", "::ffff:169.254.169.254",
        "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1", "::ffff:127.0.0.1", "::7f00:1",
        "::a9fe:a9fe",
    ],
)  # fmt: skip
def test_private_link_local_and_disguised_addresses_are_refused(address):
    assert not connectors.is_public(ipaddress.ip_address(address))


@pytest.mark.parametrize("address", ["8.8.8.8", "140.247.10.10", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert connectors.is_public(ipaddress.ip_address(address))


def test_a_name_with_any_private_address_is_refused(web):
    web.dns["mixed.example"] = ["93.184.215.14", "10.0.0.5"]
    with pytest.raises(connectors.SourceError, match="only opens public"):
        connectors.public_address("mixed.example", 443)


def test_numeric_hosts_are_checked_like_names():
    # 2130706433 is 127.0.0.1 written as one number; the real lookup turns it into the address.
    for host in ("2130706433", "0x7f.1", "localhost"):
        with pytest.raises(connectors.SourceError):
            connectors.public_address(host, 80)


# --- Fetching a link ---


def test_the_request_goes_to_the_checked_address_with_the_name_for_tls(web):
    web.dns["lab.example"] = ["93.184.215.14"]
    web.pages["https://lab.example/team"] = httpx.Response(
        200, html="<title>Lab</title><p>We study retrieval.</p>"
    )
    read = connectors.link("https://lab.example/team")
    request = web.sent[0]
    assert request.url.host == "93.184.215.14"
    assert request.headers["host"] == "lab.example"
    assert request.extensions["sni_hostname"] == "lab.example"
    assert (read.title, read.detail) == ("Lab", "lab.example")
    assert "We study retrieval." in read.text


def test_a_redirect_to_the_metadata_server_is_refused(web):
    web.dns["evil.example"] = ["93.184.215.14"]
    web.dns["metadata.google.internal"] = ["169.254.169.254"]
    web.pages["https://evil.example/"] = httpx.Response(
        302, headers={"location": "http://metadata.google.internal/computeMetadata/v1/"}
    )
    with pytest.raises(connectors.SourceError, match="only opens public"):
        connectors.link("https://evil.example/")
    assert len(web.sent) == 1  # nothing was sent to the metadata server


def test_a_redirect_to_a_private_address_literal_is_refused(web):
    web.dns["evil.example"] = ["93.184.215.14"]
    web.pages["https://evil.example/"] = httpx.Response(
        302, headers={"location": "http://10.0.0.1/"}
    )
    with pytest.raises(connectors.SourceError):
        connectors.link("https://evil.example/")


@pytest.mark.parametrize(
    "url", ["ftp://example.com/x", "https://example.com:8443/", "https://user:pw@example.com/",
            "file:///etc/passwd", "http://"],
)  # fmt: skip
def test_other_schemes_ports_and_credentials_are_refused(web, url):
    web.dns["example.com"] = ["93.184.215.14"]
    with pytest.raises(connectors.SourceError):
        connectors.link(url)
    assert web.sent == []


def test_redirects_are_followed_a_few_times_only(web):
    web.dns["loop.example"] = ["93.184.215.14"]
    web.pages["https://loop.example/"] = httpx.Response(302, headers={"location": "/"})
    with pytest.raises(connectors.SourceError, match="redirects too many"):
        connectors.link("https://loop.example/")
    assert len(web.sent) == connectors.MAX_REDIRECTS + 1


def test_a_link_without_a_scheme_gets_https_and_a_pdf_link_is_read(web):
    web.dns["arxiv.example"] = ["93.184.215.14"]
    web.pages["https://arxiv.example/pdf/1.pdf"] = httpx.Response(
        200, content=make_pdf("Sparse retrieval"), headers={"content-type": "application/pdf"}
    )
    read = connectors.link("arxiv.example/pdf/1.pdf")
    assert (read.title, read.detail) == ("1.pdf", "arxiv.example, 1 page")
    assert "Sparse retrieval" in read.text


def test_errors_and_unreadable_types_say_what_happened(web):
    web.dns["site.example"] = ["93.184.215.14"]
    web.pages["https://site.example/gone"] = httpx.Response(410)
    web.pages["https://site.example/img"] = httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})  # fmt: skip
    with pytest.raises(connectors.SourceError, match=r"error \(410\)"):
        connectors.link("https://site.example/gone")
    with pytest.raises(connectors.SourceError, match="web pages and PDFs only"):
        connectors.link("https://site.example/img")
    with pytest.raises(connectors.SourceError, match="couldn't find"):
        connectors.link("https://nowhere.example/")


def test_page_text_leaves_out_scripts_styles_and_menus():
    page = connectors.PageText()
    page.feed(
        "<html><head><title>Ada's lab</title><meta name='description' content='Retrieval lab'>"
        "<style>p{}</style><script>var x = 1</script></head><body><nav>Home About</nav>"
        "<h1>Research</h1><p>Dense &amp; sparse retrieval.</p><footer>© 2026</footer></body></html>"
    )
    text = connectors.clean("".join(page.parts))
    assert page.title == "Ada's lab" and page.description == "Retrieval lab"
    assert text == "Research\nDense & sparse retrieval."


# --- PDFs ---


def test_a_pdf_is_read_to_text():
    read = connectors.read_pdf(make_pdf("Contrastive learning for retrieval"), "cv.pdf")
    assert (read.title, read.detail) == ("cv.pdf", "1 page")
    assert read.text == "Contrastive learning for retrieval"


def test_pages_drawn_by_the_same_content_are_read_once():
    # A crafted PDF can point every page at one huge stream, which pypdf would read again for
    # each page.
    read = connectors.read_pdf(make_pdf("Shared", pages=300), "many.pdf")
    assert read.detail == "300 pages" and read.text == "Shared"


def test_reading_a_pdf_stops_at_its_deadline(monkeypatch):
    monkeypatch.setattr(connectors, "PDF_SECONDS", -1)  # already past: only the first page
    assert connectors.read_pdf(make_pdf("Once"), "x.pdf").text == "Once"


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"hello", "isn't a PDF"), (b"%PDF-1.4 broken", "couldn't read"),
     (make_pdf(""), "no text")],
)  # fmt: skip
def test_unreadable_pdfs_say_why(data, message):
    with pytest.raises(connectors.SourceError, match=message):
        connectors.read_pdf(data, "x.pdf")


# --- Other files ---

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def make_zip(parts: dict[str, str]) -> bytes:
    """A zip of these files, as Word, PowerPoint and OpenDocument files are."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return out.getvalue()


def make_docx(*paragraphs: str) -> bytes:
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    return make_zip({"word/document.xml": f"<w:document {W}><w:body>{body}</w:body></w:document>"})


def test_a_word_document_is_read_paragraph_by_paragraph():
    read = connectors.read_file(make_docx("Dense retrieval", "for recommender systems"), "cv.docx")
    assert (read.title, read.detail) == ("cv.docx", "5 words")
    assert read.text == "Dense retrieval\nfor recommender systems"


def test_slides_are_read_in_order_and_counted():
    slide = "<p:sld xmlns:p='p' {a}><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:sld>"
    data = make_zip({
        "ppt/presentation.xml": "<p:presentation xmlns:p='p'/>",
        "ppt/slides/slide10.xml": slide.format(a=A, text="Ten"),
        "ppt/slides/slide2.xml": slide.format(a=A, text="Two"),
    })  # fmt: skip
    read = connectors.read_file(data, "talk.pptx")
    assert (read.detail, read.text) == ("2 slides", "Two\nTen")


def test_an_opendocument_text_is_read_with_its_headings():
    ns = 'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"'
    content = f"<office:document-content xmlns:office='o' {ns}><text:h>Methods</text:h>" \
              "<text:p>We fine-tune <text:span>embeddings</text:span>.</text:p></office:document-content>"  # fmt: skip
    read = connectors.read_file(make_zip({"content.xml": content}), "notes.odt")
    assert read.text == "Methods\nWe fine-tune embeddings."


@pytest.mark.parametrize(
    ("data", "name", "text"),
    [(b"# Ideas\nLate interaction", "ideas.md", "# Ideas\nLate interaction"),
     (b"\\section{Intro} RAG", "paper.tex", "\\section{Intro} RAG"),
     ("Caf\u00e9 notes".encode("utf-16"), "notes.txt", "Caf\u00e9 notes"),
     (b"<title>Lab</title><script>x()</script><p>Robotics</p>", "lab.html", "Lab\nRobotics")],
)  # fmt: skip
def test_text_markdown_latex_and_html_files_are_read(data, name, text):
    assert connectors.read_file(data, name).text == text


def test_a_file_is_known_by_its_bytes_not_its_name():
    assert connectors.read_file(make_pdf("Parsing"), "cv.txt").detail == "1 page"
    assert connectors.read_file(make_docx("Parsing"), "cv").text == "Parsing"


@pytest.mark.parametrize(
    ("data", "name", "message"),
    [(b"\xd0\xcf\x11\xe0 old Word", "cv.doc", "Save it as a PDF or .docx"),
     (b"\x89PNG\r\n\x00\x00", "photo.png", "Rumi reads PDF, Word"),
     (b"MZ\x00\x00", "notes.txt", "Rumi reads PDF, Word"),
     (make_zip({"a.txt": "x"}), "archive.zip", "Rumi reads PDF, Word"),
     (b"PK\x03\x04 broken", "cv.docx", "Is it damaged"),
     (b"  \n ", "empty.md", "empty")],
)  # fmt: skip
def test_other_and_broken_files_say_what_to_do(data, name, message):
    with pytest.raises(connectors.SourceError, match=message):
        connectors.read_file(data, name)


def test_xml_with_entities_is_refused_before_it_is_parsed():
    bomb = '<!DOCTYPE d [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;">]>' \
           f"<w:document {W}><w:p><w:r><w:t>&b;</w:t></w:r></w:p></w:document>"  # fmt: skip
    with pytest.raises(connectors.SourceError, match="Rumi reads PDF, Word"):
        connectors.read_file(make_zip({"word/document.xml": bomb}), "cv.docx")


def test_entities_are_refused_in_any_encoding():
    """A DOCTYPE in UTF-16 has no "<!DOCTYPE" bytes: the parser itself refuses it."""
    bomb = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE d [<!ENTITY a "aaaaaaaaaa">]>' \
           f"<w:document {W}><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:document>"  # fmt: skip
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("word/document.xml", bomb.encode("utf-16"))
    with pytest.raises(connectors.SourceError, match="Rumi reads PDF, Word"):
        connectors.read_file(data.getvalue(), "cv.docx")


def test_a_flood_of_empty_paragraphs_stops_early():
    flood = f"<w:document {W}><w:body>{'<w:p/>' * 1_000_000}</w:body></w:document>"
    with pytest.raises(connectors.SourceError, match="no text"):  # 100,000 read, then it stops
        connectors.read_file(make_zip({"word/document.xml": flood}), "cv.docx")


def test_reading_stops_once_there_is_enough_text():
    read = connectors.read_file(make_docx(*["retrieval " * 1_000] * 50), "long.docx")
    assert len(read.text) == connectors.MAX_TEXT


def test_a_huge_text_file_is_read_only_as_far_as_it_is_kept():
    data = b"word " * 4_000_000  # 20 MB, one line
    assert len(connectors.read_file(data, "notes.txt").text) == connectors.MAX_TEXT


def test_a_zip_that_unpacks_past_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(connectors, "MAX_XML_BYTES", 1_000)
    with pytest.raises(connectors.SourceError, match="too big"):
        connectors.read_file(make_docx("word " * 500), "long.docx")


# --- Semantic Scholar ---

AUTHOR = "https://api.semanticscholar.org/graph/v1/author/"
FIELDS = "fields=name%2Caffiliations%2CpaperCount%2ChIndex"


def test_semantic_scholar_finds_authors_by_name_the_most_papers_first(web):
    web.pages[f"{AUTHOR}search?query=Ada+Lovelace+Byron&{FIELDS}&limit=8"] = httpx.Response(
        200, json={"total": 2, "data": [
            {"authorId": "9", "name": "A. Lovelace", "paperCount": 1},
            {"authorId": "1741101", "name": "Ada Lovelace", "affiliations": ["Analytical Engine"],
             "paperCount": 2, "hIndex": 1},
        ]},
    )  # fmt: skip
    assert connectors.scholar_search("  Ada Lovelace-Byron ") == [
        {"id": "1741101", "name": "Ada Lovelace", "affiliations": ["Analytical Engine"],
         "papers": 2, "h_index": 1},
        {"id": "9", "name": "A. Lovelace", "affiliations": [], "papers": 1, "h_index": 0},
    ]  # fmt: skip


def test_a_pasted_author_link_finds_that_author_only(web):
    web.pages[f"{AUTHOR}1741101?{FIELDS}"] = httpx.Response(
        200, json={"authorId": "1741101", "name": "Ada Lovelace", "affiliations": None}
    )
    found = connectors.scholar_search("https://www.semanticscholar.org/author/Ada-Lovelace/1741101")
    assert found == [{"id": "1741101", "name": "Ada Lovelace", "affiliations": [], "papers": 0,
                      "h_index": 0}]  # fmt: skip


def test_a_busy_semantic_scholar_says_so(web):
    web.pages[f"{AUTHOR}search?query=Ada&{FIELDS}&limit=8"] = httpx.Response(429)
    with pytest.raises(connectors.SourceError, match="busy"):
        connectors.scholar_search("Ada")


def test_semantic_scholar_reads_an_authors_newest_papers(web):
    base = f"{AUTHOR}1741101"
    web.pages[f"{base}?fields=name%2CpaperCount"] = httpx.Response(
        200, json={"name": "Ada Lovelace", "paperCount": 2}
    )
    web.pages[f"{base}/papers?fields=title%2Cabstract%2Cyear%2Cvenue&limit=100"] = httpx.Response(
        200,
        json={"data": [
            {"title": "Old", "year": 2019, "venue": "ACL", "abstract": "Parsing."},
            {"title": "New", "year": 2026, "venue": "", "abstract": None},
        ]},
    )  # fmt: skip
    read = connectors.scholar("1741101")
    assert (read.title, read.detail) == ("Ada Lovelace", "2 papers")
    assert read.text == "New (2026).\nOld (ACL, 2019). Parsing."
    assert read.url == "https://www.semanticscholar.org/author/1741101"


@pytest.mark.parametrize("author_id", ["", "abc", "1/papers", "1" * 21])
def test_only_an_author_id_is_read(author_id):
    with pytest.raises(connectors.SourceError, match="Pick yourself"):
        connectors.scholar(author_id)
