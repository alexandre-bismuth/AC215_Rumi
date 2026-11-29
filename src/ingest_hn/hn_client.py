"""The only code that calls Hacker News: its search API, run by Algolia (free, no key).

One request returns at most 1,000 stories. A day has about 940 (2026-10-09), so a busy day
can overflow: then the window is cut in half and each half asked again.
"""

import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
from rumi_common.files import atomic

log = logging.getLogger("ingest_hn")

API = "https://hn.algolia.com/api/v1/search_by_date"
PAGE_SIZE = 1000  # the API's maximum
RETRIES = 4


class HNClient:
    def __init__(self, transport: httpx.BaseTransport | None = None):
        self.http = httpx.Client(
            headers={"User-Agent": "rumi-ac215 (Harvard AC215 course project)"},
            timeout=60,
            transport=transport,  # a fake one in tests
        )

    def get(self, params: dict) -> dict:
        """One API answer, retried a few times on a rate limit or a server error."""
        for attempt in range(1, RETRIES + 1):
            response = self.http.get(API, params=params)
            if response.status_code not in (429, 500, 502, 503, 504):
                return response.raise_for_status().json()
            log.warning("HN API answered %d (attempt %d)", response.status_code, attempt)
            time.sleep(5 * attempt)
        raise RuntimeError(f"HN API failed {RETRIES} times")

    def close(self) -> None:
        self.http.close()


def stories(client: HNClient, start: int, end: int, raw: Path, refresh: bool = False) -> list[dict]:
    """Every story posted in [start, end) (Unix seconds), from saved pages when they exist.

    Each answer is saved unchanged under raw/, with the time it was fetched (`fetched_at` is
    added to each story returned): points keep changing on the live site, so a re-run reads the
    same numbers, and the manifest's checksum pins down what was read.
    """
    page = raw / f"stories_{start}_{end}.json"
    if page.exists() and not refresh:
        saved = json.loads(page.read_text())
    else:
        answer = client.get(
            {
                "tags": "story",
                "hitsPerPage": PAGE_SIZE,
                "numericFilters": f"created_at_i>={start},created_at_i<{end}",
            }
        )
        saved = {"fetched_at": datetime.now(UTC).isoformat(), "answer": answer}
        with atomic(page) as tmp:
            tmp.write_text(json.dumps(saved))
    answer = saved["answer"]
    if answer["nbHits"] > len(answer["hits"]) and end - start > 60:
        # More than one page: ask for each half instead (a minute can't overflow).
        middle = (start + end) // 2
        return stories(client, start, middle, raw, refresh) + stories(
            client, middle, end, raw, refresh
        )
    return [hit | {"fetched_at": saved["fetched_at"]} for hit in answer["hits"]]
