"""The connectors (connectors.py): reading PDFs and pages, GitHub and Semantic Scholar, and the
checks that keep a user's link from reaching our own network (SSRF).

No test goes on the internet: name lookups and HTTP answers are stubbed.
"""

import functools
import ipaddress
import socket
import types

import connectors
import httpx
import pytest


def make_pdf(text: str) -> bytes:
    """A one-page PDF showing `text`, written by hand (pypdf reads PDFs, it doesn't lay out text)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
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
        "64:ff9b::a9fe:a9fe", "2002:a9fe:a9fe::1", "::ffff:127.0.0.1",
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


@pytest.mark.parametrize(
    ("data", "message"),
    [(b"hello", "isn't a PDF"), (b"%PDF-1.4 broken", "couldn't read"),
     (make_pdf(""), "no text")],
)  # fmt: skip
def test_unreadable_pdfs_say_why(data, message):
    with pytest.raises(connectors.SourceError, match=message):
        connectors.read_pdf(data, "x.pdf")


# --- GitHub and Semantic Scholar ---


@pytest.mark.parametrize(
    "value", ["ada", "@ada", "https://github.com/ada", "github.com/ada/rumi", " ada "]
)
def test_github_usernames_are_found_in_what_users_type(value):
    assert connectors.github_user(value) == "ada"


@pytest.mark.parametrize("value", ["", "-ada", "a" * 40, "ada lovelace", "../etc"])
def test_impossible_github_usernames_are_refused(value):
    with pytest.raises(connectors.SourceError):
        connectors.github_user(value)


def test_github_reads_own_repositories_and_their_readmes(web):
    api = "https://api.github.com/users/ada/repos?type=owner&sort=pushed&per_page=100"
    web.pages[api] = httpx.Response(200, json=[
        {"name": "rumi", "full_name": "ada/rumi", "fork": False, "description": "Paper recommender",
         "topics": ["retrieval"]},
        {"name": "linux", "full_name": "ada/linux", "fork": True, "description": "A fork"},
    ])  # fmt: skip
    web.pages["https://raw.githubusercontent.com/ada/rumi/HEAD/README.md"] = httpx.Response(
        200, text="# Rumi\nRanks arXiv papers."
    )
    read = connectors.github("ada")
    assert (read.title, read.detail, read.url) == (
        "github.com/ada", "1 repository", "https://github.com/ada"
    )  # fmt: skip
    assert read.text == "rumi. Paper recommender. Topics: retrieval\n# Rumi\nRanks arXiv papers."


@pytest.mark.parametrize(("status", "message"), [(404, "no user named ada"), (403, "limiting")])
def test_github_errors_say_what_to_do(web, status, message):
    api = "https://api.github.com/users/ada/repos?type=owner&sort=pushed&per_page=100"
    web.pages[api] = httpx.Response(status)
    with pytest.raises(connectors.SourceError, match=message):
        connectors.github("ada")


def test_semantic_scholar_reads_an_authors_newest_papers(web):
    base = "https://api.semanticscholar.org/graph/v1/author/1741101"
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
    read = connectors.scholar("https://www.semanticscholar.org/author/Ada-Lovelace/1741101")
    assert (read.title, read.detail) == ("Ada Lovelace", "2 papers")
    assert read.text == "New (2026).\nOld (ACL, 2019). Parsing."


def test_semantic_scholar_needs_an_author_link():
    with pytest.raises(connectors.SourceError, match="author page"):
        connectors.scholar("https://www.semanticscholar.org/paper/abc")
