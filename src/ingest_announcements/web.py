"""The only code that reads the labs' sites, as a polite reader.

- **One request at a time,** and at least MIN_DELAY seconds between two requests to one site, or
  the Crawl-delay its robots file asks (Amazon Science asks 10 s).
- **Each site's robots file is obeyed:** an address it disallows is never asked for.
- **A generic name,** with no personal detail: USER_AGENT.
- **Every answer is saved unchanged** under raw/<source>/<day>/, and a re-run reads the saved
  answer instead of asking again (unless refresh), so a day can be rebuilt as it was.
"""

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from rumi_common.files import atomic

log = logging.getLogger("ingest_announcements")

USER_AGENT = "rumi-ac215 (Harvard AC215 course project)"
MIN_DELAY = 1.0  # seconds between two requests to one site
MAX_DELAY = 30.0  # the longest Crawl-delay or Retry-After we wait
RETRIES = 3  # a rate limit (429) or a server error (5xx) is asked again, up to this many times


class Unreachable(RuntimeError):
    """The site did not answer, kept answering with an error, or refused us (401, 403 or any
    other client error): the lab fails for the day, so a site that starts refusing is noticed."""


class Gone(RuntimeError):
    """The page is not there (404, 410): skipped, not a failure."""


class Disallowed(RuntimeError):
    """The site's robots file disallows this address: never asked for."""


def raw_name(url: str, suffix: str) -> str:
    """The file a page is saved as: its last path segment, made safe, plus a short hash of the
    whole address so two addresses never share a file."""
    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1] or "index"
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in last)[:80]
    return f"{safe}-{hashlib.sha256(url.encode()).hexdigest()[:8]}{suffix}"


class Web:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.http = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=30,
            follow_redirects=True,
            transport=transport,  # a fake one in tests
        )
        self.sleep = sleep  # a fake one in tests
        self.robots: dict[str, RobotFileParser] = {}
        self.last_request: dict[str, float] = {}

    def close(self) -> None:
        self.http.close()

    def get(self, url: str, saved: Path, refresh: bool = False) -> bytes:
        """The answer's bytes: from `saved` if a run already fetched it, else from the site,
        then saved there. Raises Disallowed, Gone or Unreachable."""
        if saved.exists() and not refresh:
            return saved.read_bytes()
        if not self.allowed(url):
            raise Disallowed(url)
        content = self.request(url)
        with atomic(saved) as tmp:
            tmp.write_bytes(content)
        log_file = saved.parent / "fetched.jsonl"  # when each answer was read, and from where
        with log_file.open("a") as f:
            f.write(json.dumps({"url": url, "file": saved.name,
                                "fetched_at": datetime.now(UTC).isoformat()}) + "\n")  # fmt: skip
        return content

    def allowed(self, url: str) -> bool:
        host = urlparse(url).netloc
        if host not in self.robots:
            parser = RobotFileParser()
            try:
                parser.parse(self.request(f"https://{host}/robots.txt").decode().splitlines())
            except Gone:
                parser.parse([])  # no robots file (404, 410): everything is allowed
            self.robots[host] = parser
        return self.robots[host].can_fetch(USER_AGENT, url)

    def wait_turn(self, host: str) -> None:
        robots = self.robots.get(host)
        delay = (robots.crawl_delay(USER_AGENT) if robots else None) or 0
        delay = min(max(MIN_DELAY, float(delay)), MAX_DELAY)
        since = time.monotonic() - self.last_request.get(host, -delay)
        if since < delay:
            self.sleep(delay - since)
        self.last_request[host] = time.monotonic()

    def request(self, url: str) -> bytes:
        """One answer, retried on a rate limit, a server error or a network failure."""
        host = urlparse(url).netloc
        for attempt in range(1, RETRIES + 1):
            self.wait_turn(host)
            try:
                response = self.http.get(url)
            except httpx.TransportError as error:
                log.warning("%s unreachable: %r (attempt %d)", url, error, attempt)
                self.sleep(5 * attempt)
                continue
            status = response.status_code
            if status in (404, 410):
                raise Gone(f"{url}: {status}")
            if 400 <= status < 500 and status != 429:
                raise Unreachable(f"{url}: refused ({status})")
            if status < 400:
                return response.content
            log.warning("%s answered %d (attempt %d)", url, status, attempt)
            wait = response.headers.get("Retry-After", "")
            self.sleep(min(float(wait), MAX_DELAY) if wait.isdigit() else 5 * attempt)
        raise Unreachable(f"{url}: no answer after {RETRIES} attempts")
