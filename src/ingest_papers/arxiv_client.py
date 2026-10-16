"""The only place that talks to arXiv: one polite HTTP client.

arXiv's terms for automated access: at most one request every 3 seconds, and a
User-Agent that says who we are and how to reach us. Every request in this
step (API listing, HTML, PDF, figure files) goes through `ArxivClient.get`,
so the limit holds across all of them.
"""

import logging
import os
import time

import httpx

log = logging.getLogger(__name__)

MIN_INTERVAL_S = 3.0
MAX_ATTEMPTS = 3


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
        self._last_request_at = 0.0  # time.monotonic() of our previous request

    def get(self, url: str, params: dict | None = None) -> httpx.Response:
        """GET with at least 3 s between requests and up to 3 attempts.

        404 is returned, not retried: for us it is an answer ("this paper has
        no HTML version"), not a failure. Other errors (timeouts, 429, 5xx) are
        retried with exponential backoff: 3, 6, 12 s.
        """
        for attempt in range(1, MAX_ATTEMPTS + 1):
            wait = MIN_INTERVAL_S - (time.monotonic() - self._last_request_at)
            if wait > 0:
                time.sleep(wait)
            self._last_request_at = time.monotonic()
            try:
                response = self._http.get(url, params=params)
                if response.status_code == 404:
                    return response
                response.raise_for_status()
                return response
            except httpx.HTTPError as err:
                log.warning("GET %s failed (%s), attempt %d/%d", url, err, attempt, MAX_ATTEMPTS)
                if attempt < MAX_ATTEMPTS:
                    time.sleep(MIN_INTERVAL_S * 2 ** (attempt - 1))
        raise RuntimeError(f"Giving up on {url} after {MAX_ATTEMPTS} attempts")

    def close(self) -> None:
        self._http.close()
