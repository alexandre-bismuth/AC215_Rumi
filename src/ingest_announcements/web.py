"""The only code that reads the labs' sites, as a polite reader.

- **One request at a time,** and at least MIN_DELAY seconds between two requests to one site, or
  the Crawl-delay its robots file asks (Amazon Science asks 10 s). A site asking more than
  MAX_DELAY fails its lab: we can't read it politely within a run.
- **Each site's robots file is obeyed:** an address it disallows is never asked for, and that
  holds for every address a redirect leads to.
- **Only the lab's own sites:** an address that isn't https on one of the lab's hosts, including
  where a redirect leads, is never asked for.
- **Bounded:** at most MAX_BYTES and MAX_SECONDS an answer.
- **A generic name,** with no personal detail: USER_AGENT.
- **Every answer is saved unchanged** under raw/<source>/<day>/, never replaced: a re-run reads the
  saved answer instead of asking again, so a day can be rebuilt as it was.
"""

import hashlib
import json
import logging
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from rumi_common.files import atomic

log = logging.getLogger("ingest_announcements")

USER_AGENT = "rumi-ac215 (Harvard AC215 course project)"
MIN_DELAY = 1.0  # seconds between two requests to one site
MAX_DELAY = 30.0  # the longest Crawl-delay we honour (more fails the lab) or Retry-After we wait
RETRIES = 3  # a rate limit (429) or a server error (5xx) is asked again, up to this many times
MAX_REDIRECTS = 5
MAX_BYTES = 10_000_000  # the largest post page of 12/03 was 0.9 MB, the largest feed 0.9 MB
MAX_SECONDS = 60  # for one answer, all of it


class Unreachable(RuntimeError):
    """The site did not answer, kept answering with an error, refused us (401, 403 or any other
    client error), or asks for a crawl delay we can't honour: the lab fails for the day, so a
    site that starts refusing is noticed."""


class Skipped(RuntimeError):
    """This address is not read, and its post is skipped and counted: `reason` says why."""

    reason = "skipped"


class Gone(Skipped):
    reason = "gone"  # 404, 410


class Disallowed(Skipped):
    reason = "robots"  # the site's robots file disallows it


class Offsite(Skipped):
    reason = "other site"  # not https on one of the lab's hosts


class TooLarge(Skipped):
    reason = "too large"  # over MAX_BYTES


def raw_name(url: str, suffix: str) -> str:
    """The file a page is saved as: its last path segment, made safe, plus a short hash of the
    whole address so two addresses never share a file."""
    last = urlparse(url).path.rstrip("/").rsplit("/", 1)[-1] or "index"
    safe = "".join(c if c.isalnum() or c in "-_." else "-" for c in last)[:80]
    return f"{safe}-{hashlib.sha256(url.encode()).hexdigest()[:8]}{suffix}"


def on_hosts(url: str, hosts: tuple[str, ...]) -> bool:
    """True if `url` is https on one of `hosts`, with no user or password in it."""
    parts = urlparse(url)
    return parts.scheme == "https" and parts.hostname in hosts and "@" not in parts.netloc


class Web:
    def __init__(self, transport: httpx.BaseTransport | None = None, sleep=time.sleep):
        self.http = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=30,
            follow_redirects=False,  # followed by hand: each address is checked
            transport=transport,  # a fake one in tests
        )
        self.sleep = sleep  # a fake one in tests
        self.robots: dict[str, RobotFileParser] = {}
        self.last_request: dict[str, float] = {}

    def close(self) -> None:
        self.http.close()

    def get(self, url: str, saved: Path, hosts: tuple[str, ...], valid=None) -> bytes:
        """The answer's bytes: from `saved` if a run already fetched it, else from the site
        (following redirects within `hosts`), then saved there. An answer that `valid` refuses
        (an error page where a feed should be) is not saved: Unreachable, and the next run asks
        again. Raises Skipped or Unreachable."""
        if saved.exists():
            return saved.read_bytes()
        for _ in range(MAX_REDIRECTS + 1):
            if not on_hosts(url, hosts):
                raise Offsite(url)
            if not self.allowed(url):
                raise Disallowed(url)
            content, location = self.request(url)
            if location is None:
                break
            url = urljoin(url, location)
        else:
            raise Unreachable(f"{url}: more than {MAX_REDIRECTS} redirects")
        if valid and not valid(content):
            raise Unreachable(f"{url}: not what was expected (an error page?)")
        with atomic(saved) as tmp:
            tmp.write_bytes(content)
        log_file = saved.parent / "fetched.jsonl"  # when each answer was read, and from where
        with log_file.open("a") as f:
            f.write(json.dumps({"url": url, "file": saved.name,
                                "fetched_at": datetime.now(UTC).isoformat()}) + "\n")  # fmt: skip
        return content

    def allowed(self, url: str) -> bool:
        host = urlparse(url).hostname
        if host not in self.robots:
            parser, robots = RobotFileParser(), f"https://{host}/robots.txt"
            try:
                for _ in range(MAX_REDIRECTS + 1):  # a robots file may move, on its own host
                    content, location = self.request(robots)
                    if location is None:
                        parser.parse(content.decode(errors="replace").splitlines())
                        break
                    robots = urljoin(robots, location)
                    if not on_hosts(robots, (host,)):
                        raise Unreachable(f"{host}: robots file redirected to {robots}")
                else:
                    raise Unreachable(f"{host}: robots file redirected too often")
            except Gone:
                parser.parse([])  # no robots file (404, 410): everything is allowed
            self.robots[host] = parser
        return self.robots[host].can_fetch(USER_AGENT, url)

    def wait_turn(self, host: str) -> None:
        robots = self.robots.get(host)
        delay = float((robots.crawl_delay(USER_AGENT) if robots else None) or 0)
        if delay > MAX_DELAY:
            raise Unreachable(f"{host} asks for {delay:.0f} s between requests")
        delay = max(MIN_DELAY, delay)
        since = time.monotonic() - self.last_request.get(host, -delay)
        if since < delay:
            self.sleep(delay - since)
        self.last_request[host] = time.monotonic()

    def request(self, url: str) -> tuple[bytes, str | None]:
        """One answer: (its bytes, None), or (b"", where it redirects). Retried on a rate limit,
        a server error, a network failure or an answer slower than MAX_SECONDS."""
        host = urlparse(url).hostname  # lower-cased: one host, one timer
        for attempt in range(1, RETRIES + 1):
            self.wait_turn(host)
            try:
                with self.http.stream("GET", url) as response:
                    status = response.status_code
                    if status in (404, 410):
                        raise Gone(f"{url}: {status}")
                    if 300 <= status < 400 and response.headers.get("location"):
                        return b"", response.headers["location"]
                    if 400 <= status < 500 and status != 429:
                        raise Unreachable(f"{url}: refused ({status})")
                    if status < 400:
                        return self.body(url, response), None
                    log.warning("%s answered %d (attempt %d)", url, status, attempt)
                    wait = response.headers.get("Retry-After", "")
            except httpx.TransportError as error:
                log.warning("%s unreachable: %r (attempt %d)", url, error, attempt)
                self.sleep(5 * attempt)
                continue
            self.sleep(min(float(wait), MAX_DELAY) if wait.isdigit() else 5 * attempt)
        raise Unreachable(f"{url}: no answer after {RETRIES} attempts")

    @staticmethod
    def body(url: str, response: httpx.Response) -> bytes:
        deadline, content = time.monotonic() + MAX_SECONDS, bytearray()
        for chunk in response.iter_bytes():
            content += chunk
            if len(content) > MAX_BYTES:
                raise TooLarge(f"{url}: over {MAX_BYTES} bytes")
            if time.monotonic() > deadline:
                raise httpx.ReadTimeout(f"{url}: over {MAX_SECONDS} s")
        return bytes(content)
