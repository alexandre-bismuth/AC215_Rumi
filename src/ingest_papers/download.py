"""Download raw files from arXiv into /data/raw/arxiv/<day>/.

    listing/<category>_<start>.xml   API responses, saved unchanged
    html/<id>.html                   the paper's HTML version, if it has one
    pdf/<id>.pdf                     only when there is no HTML

Figure files are not downloaded: process_papers records each figure's arXiv URL, and
only the few figures shown to users are fetched later.

Every function skips files that already exist (idempotent), so a re-run after
a failure doesn't ask arXiv again. Files are written whole or not at all (atomic), so a
run stopped halfway never leaves a half file that later runs would skip.
"""

import logging
from datetime import date
from pathlib import Path

from arxiv_client import ArxivClient
from normalize import parse_listing
from rumi_common.files import atomic

log = logging.getLogger(__name__)

EXPORT = "https://export.arxiv.org"  # arXiv's copy of the site for programs (arxiv_client.py)
API_URL = f"{EXPORT}/api/query"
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
        fetch = refresh or not page.exists()
        if fetch:
            params = {
                "search_query": query,
                "start": start,
                "max_results": PAGE_SIZE,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            xml_bytes = client.get(API_URL, params).content
        else:
            xml_bytes = page.read_bytes()
        total, entries = parse_listing(xml_bytes)  # an error page raises here, before it is kept
        if fetch:
            with atomic(page) as tmp:
                tmp.write_bytes(xml_bytes)  # raw layer: exactly what arXiv sent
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

    try:
        r = client.get(f"{EXPORT}/html/{vid}")
        if r.status_code == 200 and is_arxiv_html(r.content):
            with atomic(html_path) as tmp:
                tmp.write_bytes(r.content)
            return "html"
    except RuntimeError:
        # For some papers without an HTML version, export.arxiv.org answers 429 (too many
        # requests) instead of 404, even at 3 s between requests (4 papers of 2026-10-09,
        # in 3 runs). The PDF is still there.
        log.warning("%s: HTML kept failing, trying the PDF", vid)

    r = client.get(f"{EXPORT}/pdf/{vid}")
    if r.status_code == 200 and r.content.startswith(b"%PDF"):
        with atomic(pdf_path) as tmp:
            tmp.write_bytes(r.content)
        return "pdf"

    log.warning("%s: no HTML and no PDF (last status %d)", vid, r.status_code)
    return None
