"""Titles and abstracts of the snapshot's papers, from the arXiv API.

Cached in a JSONL file, written after every request, so a rerun (or a run that stopped halfway)
only asks arXiv for the papers it doesn't have yet.

arXiv's rules for its API, as in src/ingest_papers/arxiv_client.py (copied, not imported: steps
never import each other, ADR 0009): at most one request every 3 s, and a User-Agent with a
contact address.
"""

import json
import logging
import time
import xml.etree.ElementTree as ET
from pathlib import Path

import httpx

log = logging.getLogger(__name__)

API_URL = "https://export.arxiv.org/api/query"
BATCH = 100  # ids per request
API_INTERVAL_S = 3.0  # 3 s between requests
RETRY_BACKOFF_S = 15.0  # without a Retry-After: wait 15 s, then 30 s
MAX_ATTEMPTS = 3
ATOM = {"atom": "http://www.w3.org/2005/Atom"}


def retry_wait(error: httpx.HTTPError, attempt: int) -> float:
    """arXiv's Retry-After if it sent one, else 15 s, then 30 s."""
    response = getattr(error, "response", None)  # timeouts have no response
    retry_after = response.headers.get("Retry-After", "") if response is not None else ""
    return float(retry_after) if retry_after.isdigit() else RETRY_BACKOFF_S * 2 ** (attempt - 1)


class ArxivApi:
    """The only code in this step that talks to arXiv: one request at a time, 3 s apart."""

    def __init__(self, contact_email: str, transport: httpx.BaseTransport | None = None):
        self._http = httpx.Client(
            headers={"User-Agent": f"Rumi (AC215 course project; {contact_email})"},
            timeout=60,
            follow_redirects=True,
            transport=transport,  # tests pass a fake network here
        )
        self._last_request_done = 0.0  # time.monotonic() when the previous request ended

    def fetch(self, ids: list[str]) -> bytes:
        """The API's Atom feed for these ids, with up to 3 attempts."""
        params = {"id_list": ",".join(ids), "max_results": len(ids)}
        for attempt in range(1, MAX_ATTEMPTS + 1):
            wait = API_INTERVAL_S - (time.monotonic() - self._last_request_done)
            if wait > 0:
                time.sleep(wait)
            try:
                response = self._http.get(API_URL, params=params)
                response.raise_for_status()
                return response.content
            except httpx.HTTPError as err:
                error = err
            finally:
                self._last_request_done = time.monotonic()
            log.warning("arXiv API failed (%s), attempt %d/%d", error, attempt, MAX_ATTEMPTS)
            if attempt < MAX_ATTEMPTS:
                time.sleep(retry_wait(error, attempt))
        raise RuntimeError(f"arXiv API: giving up after {MAX_ATTEMPTS} attempts")

    def close(self) -> None:
        self._http.close()


def parse_feed(xml_bytes: bytes) -> dict[str, dict]:
    """{arxiv_id: {"title", "abstract"}}, ids without their version. arXiv leaves out the ids
    it doesn't know (no entry, no error)."""
    papers = {}
    for entry in ET.fromstring(xml_bytes).findall("atom:entry", ATOM):
        # <id> is http://arxiv.org/abs/2410.01234v2, or .../abs/hep-th/9901001v3 for old ids.
        arxiv_id = entry.findtext("atom:id", "", ATOM).split("/abs/", 1)[1].rsplit("v", 1)[0]
        papers[arxiv_id] = {
            "title": clean(entry.findtext("atom:title", "", ATOM)),
            "abstract": clean(entry.findtext("atom:summary", "", ATOM)),
        }
    return papers


def clean(text: str) -> str:
    return " ".join(text.split())  # titles and abstracts contain line breaks and double spaces


def read_cache(cache: Path) -> dict[str, dict | None]:
    if not cache.exists():
        return {}
    records = (json.loads(line) for line in cache.read_text().splitlines() if line)
    return {r["arxiv_id"]: (r if r["title"] is not None else None) for r in records}


def fetch_metadata(ids: list[str], cache: Path, api: ArxivApi) -> tuple[dict, dict]:
    """({arxiv_id: {"arxiv_id", "title", "abstract"} or None if arXiv doesn't know it}, counts)."""
    known = read_cache(cache)
    wanted = sorted(set(ids))
    missing = [i for i in wanted if i not in known]
    log.info(
        "%d papers: %d cached, %d to fetch", len(wanted), len(wanted) - len(missing), len(missing)
    )
    cache.parent.mkdir(parents=True, exist_ok=True)
    with cache.open("a") as f:
        for n, start in enumerate(range(0, len(missing), BATCH), 1):
            batch = missing[start : start + BATCH]
            found = parse_feed(api.fetch(batch))
            if not found and len(batch) > 1:
                # More likely a hiccup at arXiv than a whole batch of unknown papers: don't
                # cache them as unknown.
                raise RuntimeError(f"arXiv returned none of {len(batch)} papers ({batch[0]}…)")
            for arxiv_id in batch:
                record = {"arxiv_id": arxiv_id, "title": None, "abstract": None}
                record.update(found.get(arxiv_id, {}))
                f.write(json.dumps(record) + "\n")
                known[arxiv_id] = record if record["title"] is not None else None
            f.flush()  # an interrupted run keeps every finished batch
            if n % 10 == 0:
                log.info("fetched %d of %d", min(start + BATCH, len(missing)), len(missing))
    papers = {i: known[i] for i in wanted}
    stats = {
        "papers": len(wanted),
        "from_cache": len(wanted) - len(missing),
        "fetched": len(missing),
        "unknown_to_arxiv": sum(p is None for p in papers.values()),
    }
    return papers, stats
