"""Download raw files from arXiv into /data/raw/arxiv/<day>/.

    feed.xml                         the nightly feed the edition was listed from, unchanged
    listing/ids_<start>.xml          API responses for the edition's papers, saved unchanged
    listing/<category>_<start>.xml   API responses for a submission day, saved unchanged
    html/<id>.html                   the paper's HTML version, if it has one
    pdf/<id>.pdf                     only when there is no HTML

Figure files are not downloaded: process_papers records each figure's arXiv URL, and
only the few figures shown to users are fetched later.

Every function skips files that already exist (idempotent), so a re-run after
a failure doesn't ask arXiv again. Files are written whole or not at all (atomic), so a
run stopped halfway never leaves a half file that later runs would skip.
"""

import logging
from datetime import datetime, timedelta
from pathlib import Path

from arxiv_client import ArxivClient
from normalize import parse_listing
from rumi_common.files import atomic

log = logging.getLogger(__name__)

EXPORT = "https://export.arxiv.org"  # arXiv's copy of the site for programs (arxiv_client.py)
API_URL = f"{EXPORT}/api/query"
PAGE_SIZE = 200  # papers per API request; a busy category has ~150-300 per day
ID_BATCH = 100  # papers asked by id per API request: ~470 a day in 5 requests, a short URL
# arXiv's nightly feed: the latest batch announced in these categories, rebuilt soon after
# midnight Eastern, Monday to Friday (rss.arxiv.org/rss/cs.CL+cs.LG).
FEED_URL = "https://rss.arxiv.org/rss/"


def fetch_feed(client: ArxivClient, categories: list[str]) -> bytes:
    """The nightly feed for these categories, as arXiv sent it."""
    response = client.get(FEED_URL + "+".join(categories))
    return response.raise_for_status().content


def versioned(paper: dict) -> str:
    return f"{paper['id']}v{paper['version']}"


def download_by_id(
    client: ArxivClient, ids: list[str], out_dir: Path, refresh: bool
) -> tuple[list[dict], set[str]]:
    """The papers with these versioned ids ("2612.02458v1"), from the API, ID_BATCH at a time.

    A saved answer is reused only if it holds exactly its batch's papers. Returns the papers, and
    the ids the API didn't return (the caller decides how many are too many).
    """
    papers, missing = [], set()
    for start in range(0, len(ids), ID_BATCH):
        batch = ids[start : start + ID_BATCH]
        page = out_dir / f"ids_{start:05d}.xml"
        entries = None
        if page.exists() and not refresh:
            entries = parse_listing(page.read_bytes())[1]
        if entries is None or {versioned(p) for p in entries} != set(batch):
            params = {"id_list": ",".join(batch), "max_results": len(batch)}
            xml_bytes = client.get(API_URL, params).content
            entries = parse_listing(xml_bytes)[1]  # an error page raises here, before it is kept
            with atomic(page) as tmp:
                tmp.write_bytes(xml_bytes)  # raw layer: exactly what arXiv sent
        not_returned = set(batch) - {versioned(p) for p in entries}
        if not_returned:
            log.error(
                "the API did not return %d papers: %s", len(not_returned), sorted(not_returned)
            )
        papers += entries
        missing |= not_returned
    return papers, missing


def download_listing(
    client: ArxivClient,
    category: str,
    window: tuple[datetime, datetime],
    out_dir: Path,
    refresh: bool,
) -> list[dict]:
    """All papers in `category` submitted in the UTC window [start, end), one API page at a time.

    The API only contains announced papers, so a day is complete 1-3 days later
    (after the weekend for Friday). `refresh` re-fetches pages saved too early.
    """
    # The API's bounds are minutes, both included: a UTC day is [YYYYMMDD0000 TO YYYYMMDD2359].
    first, last = window[0], window[1] - timedelta(minutes=1)
    query = f"cat:{category} AND submittedDate:[{first:%Y%m%d%H%M} TO {last:%Y%m%d%H%M}]"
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
    log.info("%s from %s: %d papers (API total %d)", category, first, len(papers), total)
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
