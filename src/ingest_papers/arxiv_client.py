"""The only place that talks to arXiv: one polite HTTP client.

arXiv's rules for programs:
- the API (`export.arxiv.org/api/query`, our listing): at most one request every 3 seconds;
- full text (HTML, PDF) from `export.arxiv.org`, the copy of the site arXiv sets aside for
  programs. We never fetch from `arxiv.org` itself, which asks crawlers for 15 s between
  requests (Crawl-delay in its robots.txt);
- a User-Agent that says who we are and how to reach us.

For full text, arXiv's bulk-data page suggests "bursts at 4 requests per second with a 1
second sleep, per burst" (info.arxiv.org/help/bulk_data.html). We stay simpler and below
it: one request, then 1 s of sleep, counted from the end of the previous request.

Every request in this step goes through `ArxivClient.get`, one at a time, so the limits
hold across all of them.
"""

import logging
import os
import time
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

API_INTERVAL_S = 3.0  # API: 3 s between requests
FULLTEXT_INTERVAL_S = 1.0  # full text: 1 s between requests
RETRY_BACKOFF_S = 15.0  # without a Retry-After from arXiv: wait 15 s, then 30 s, 60 s... and retry
MAX_RETRY_AFTER_S = 300.0  # a longer Retry-After would stall the run: 5 min at most
MAX_ATTEMPTS = 3  # full text: a paper that fails falls back to its PDF, or is skipped
# The listing: without it the whole edition fails, as on 12/10, when arXiv answered 429 to 3
# attempts in 45 s, twice. 6 attempts wait 15, 30, 60, 120 and 240 s: up to 8 min in all.
API_MAX_ATTEMPTS = 6


def retry_wait(error: httpx.HTTPError, attempt: int) -> float:
    """Seconds to wait before retrying: arXiv's Retry-After if it sent one (with a 429 or
    503), up to 5 min, else 15 s, then twice as long each time."""
    response = getattr(error, "response", None)  # timeouts have no response
    retry_after = response.headers.get("Retry-After", "") if response is not None else ""
    if retry_after.isdigit():
        return min(float(retry_after), MAX_RETRY_AFTER_S)
    return RETRY_BACKOFF_S * 2 ** (attempt - 1)


class ArxivClient:
    def __init__(self) -> None:
        # The contact address comes from the environment so it isn't committed.
        email = os.environ.get("ARXIV_CONTACT_EMAIL")
        if not email:
            raise SystemExit(
                "Set ARXIV_CONTACT_EMAIL (arXiv asks for a contact address in the User-Agent)."
            )
        self._http = httpx.Client(
            headers={"User-Agent": f"Rumi (AC215 course project; {email})"},
            timeout=60,
            follow_redirects=True,  # arXiv redirects between URL forms
        )
        self._last_request_done = 0.0  # time.monotonic() when our previous request ended

    def _wait_for_turn(self, url: str) -> None:
        """Sleep until arXiv's rule for `url` allows the next request."""
        gap = API_INTERVAL_S if urlparse(url).path.startswith("/api/") else FULLTEXT_INTERVAL_S
        wait = gap - (time.monotonic() - self._last_request_done)
        if wait > 0:
            time.sleep(wait)

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        """GET at arXiv's rate, with up to 3 attempts (6 for the API, which lists the edition).

        A 4xx other than 429 is returned, not retried: it is an answer (404: "this paper has
        no HTML version"; 400: a bad query, explained in the feed), and asking again won't
        change it. Timeouts, 429 and 5xx are retried after the wait `retry_wait` gives.
        """
        attempts = API_MAX_ATTEMPTS if urlparse(url).path.startswith("/api/") else MAX_ATTEMPTS
        for attempt in range(1, attempts + 1):
            self._wait_for_turn(url)
            try:
                response = self._http.get(url, params=params)
                if response.status_code != 429 and response.status_code < 500:
                    return response
                response.raise_for_status()
            except httpx.HTTPError as err:
                error = err
            finally:
                self._last_request_done = time.monotonic()
            log.warning("GET %s failed (%s), attempt %d/%d", url, error, attempt, attempts)
            if attempt < attempts:
                wait = retry_wait(error, attempt)
                log.warning("retrying in %.0f s", wait)
                time.sleep(wait)
        raise RuntimeError(f"Giving up on {url} after {attempts} attempts")

    def close(self) -> None:
        self._http.close()
