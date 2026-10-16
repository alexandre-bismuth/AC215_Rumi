"""Download raw files from arXiv into /data/raw/arxiv/<day>/.

    listing/<category>_<start>.xml   API responses, saved unchanged
    html/<id>.html                   the paper's HTML version, if it has one
    html/<id>/<file>                 figure files the HTML refers to
    pdf/<id>.pdf                     only when there is no HTML

Every function skips files that already exist (idempotent), so a re-run after
a failure doesn't ask arXiv again.
"""

import logging
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlparse

from arxiv_client import ArxivClient
from bs4 import BeautifulSoup
from normalize import parse_listing

log = logging.getLogger(__name__)

API_URL = "https://export.arxiv.org/api/query"
PAGE_SIZE = 200  # papers per API request; a busy category has ~150-300 per day


def download_listing(
    client: ArxivClient, category: str, day: date, out_dir: Path, refresh: bool
) -> list[dict]:
    """All papers in `category` submitted on `day` (UTC), one API page at a time.

    The API only contains announced papers, so a day is complete 1-3 days later
    (after the weekend for Friday). `refresh` re-fetches pages saved too early.
    """
    ymd = day.strftime("%Y%m%d")
    query = f"cat:{category} AND submittedDate:[{ymd}0000 TO {ymd}2359]"
    out_dir.mkdir(parents=True, exist_ok=True)

    papers, start, total = [], 0, None
    while total is None or start < total:
        page = out_dir / f"{category}_{start:05d}.xml"
        if page.exists() and not refresh:
            xml_bytes = page.read_bytes()
        else:
            params = {
                "search_query": query,
                "start": start,
                "max_results": PAGE_SIZE,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            xml_bytes = client.get(API_URL, params).content
            page.write_bytes(xml_bytes)  # raw layer: exactly what arXiv sent
        total, entries = parse_listing(xml_bytes)
        papers += entries
        if not entries:  # the API occasionally returns an empty page early; stop rather than loop
            break
        start += PAGE_SIZE
    log.info("%s on %s: %d papers (API total %d)", category, day, len(papers), total)
    return papers


def is_arxiv_html(body: bytes) -> bool:
    """arXiv HTML papers are made by LaTeXML: the paper is inside <article class="ltx_document">.

    This catches a 200 response that is really an error or placeholder page.
    """
    return b"ltx_document" in body


def download_fulltext(client: ArxivClient, paper: dict, raw: Path) -> str | None:
    """HTML first, PDF only if there is no HTML. Returns 'html', 'pdf', or None if neither."""
    # Pin the version so a re-run gets the same document even if v2 appears.
    vid = f"{paper['id']}v{paper['version']}"
    html_path = raw / "html" / f"{paper['id']}.html"
    pdf_path = raw / "pdf" / f"{paper['id']}.pdf"
    if html_path.exists():
        return "html"
    if pdf_path.exists():
        return "pdf"

    r = client.get(f"https://arxiv.org/html/{vid}")
    if r.status_code == 200 and is_arxiv_html(r.content):
        html_path.parent.mkdir(parents=True, exist_ok=True)
        html_path.write_bytes(r.content)
        return "html"

    r = client.get(f"https://arxiv.org/pdf/{vid}")
    if r.status_code == 200 and r.content.startswith(b"%PDF"):
        pdf_path.parent.mkdir(parents=True, exist_ok=True)
        pdf_path.write_bytes(r.content)
        return "pdf"

    log.warning("%s: no HTML and no PDF (last status %d)", vid, r.status_code)
    return None


def figure_files(html: bytes, vid: str) -> list[tuple[str, str]]:
    """Figure files an arXiv HTML page refers to, as (url, relative save path).

    Figures are <figure class="ltx_figure"> inside the paper. Their graphic is an
    <img> or an <object> (SVG); 57 of 114 figures in our sample were <object>
    SVGs, which Docling misses, hence this function. Inline <svg> figures are
    already inside the HTML file, so they need no download.
    """
    page_url = f"https://arxiv.org/html/{vid}"
    article = BeautifulSoup(html, "lxml").find("article", class_="ltx_document")
    if article is None:
        return []
    files = []
    for figure in article.select("figure.ltx_figure"):
        refs = [img.get("src") for img in figure.find_all("img")]
        refs += [obj.get("data") for obj in figure.find_all("object")]
        for ref in filter(None, refs):
            url = urljoin(page_url, ref)
            parsed = urlparse(url)
            prefix = f"/html/{vid}/"
            # Only files of this paper on arxiv.org; the save path can't escape its folder.
            if (
                parsed.netloc != "arxiv.org"
                or not parsed.path.startswith(prefix)
                or ".." in parsed.path
            ):
                log.warning("%s: skipping figure file outside the paper: %s", vid, url)
                continue
            files.append((url, parsed.path.removeprefix(prefix)))
    return list(dict.fromkeys(files))  # drop duplicates, keep order


def download_figures(client: ArxivClient, paper: dict, raw: Path) -> int:
    """Save the figure files of a paper's HTML into html/<id>/. Returns how many files exist."""
    vid = f"{paper['id']}v{paper['version']}"
    html_path = raw / "html" / f"{paper['id']}.html"
    count = 0
    for url, relative in figure_files(html_path.read_bytes(), vid):
        path = raw / "html" / paper["id"] / relative
        if not path.exists():
            r = client.get(url)
            if r.status_code != 200:
                log.warning("%s: figure file %s returned %d", vid, url, r.status_code)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(r.content)
        count += 1
    return count
