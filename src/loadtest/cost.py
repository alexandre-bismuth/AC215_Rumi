"""Cost per user per day, the proposal's second metric, from a load test's request counts.

    cost = API time + frontend time + embed's instance time + Cloud SQL's daily share + Gemini

- Cloud Run bills the api and frontend only while they handle requests (request-based billing), per
  vCPU-second and GiB-second. Counting each request's own time is an upper bound: requests that
  overlap on one instance share its time.
- embed runs on a GPU, which needs instance-based billing: its L4, 4 vCPUs and 16 GiB are billed
  for as long as an instance is up, and Cloud Run keeps an idle GPU instance up to 10 minutes after
  its last request. So what costs is how often searches come, not the 0.3 s each one uses: one
  search an hour keeps it up 10 minutes of every hour. See embed_hours().
- The daily run embeds the day's papers on embed too: about 10 minutes, plus the idle 10.
- Cloud SQL and the daily run cost the same whatever the traffic, so each user carries their daily
  cost divided by the number of users.

Prices are inputs (Prices): change them in one place when Google's change.
"""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Prices:
    """US dollars. Cloud Run's list prices in us-east4 (Tier 1), checked against
    https://cloud.google.com/run/pricing on 11/29 (request-based) and 12/03 (instance-based)."""

    vcpu_second: float = 0.000024  # request-based billing: the api and frontend
    gib_second: float = 0.0000025
    per_request: float = 0.0000004  # $0.40 per million requests
    instance_vcpu_second: float = 0.000018  # instance-based billing: embed, which has a GPU
    instance_gib_second: float = 0.000002
    l4_second: float = 0.0001867  # an NVIDIA L4 without zonal redundancy, ~$0.67 an hour
    cloud_sql_month: float = 9.0  # db-f1-micro and 10 GB of SSD, as billed (ADR 0023)


@dataclass(frozen=True)
class Service:
    """A Cloud Run service's size, as deployed (deploy-app.yml)."""

    vcpu: float
    gib: float


LIST_PRICES = Prices()
API = Service(vcpu=1, gib=1)
FRONTEND = Service(vcpu=1, gib=0.5)
EMBED = Service(vcpu=4, gib=16)  # the least Cloud Run allows with an L4 (deploy-embed.yml)
EMBED_IDLE_MINUTES = 10  # an idle GPU instance stays up "up to 10 minutes" (Cloud Run's docs)
EMBED_START_SECONDS = 45  # a cold start before embed answers (measured 41–47 s)
DAILY_INDEX_MINUTES = 10  # embedding a busy day's papers on the L4 (~3x 10/09's 206 s)
ACTIVE_HOURS = 24  # the hours searches are spread over: users in every time zone


def embed_hours(searches: float, active_hours: float = ACTIVE_HOURS) -> float:
    """Hours embed's instance is up in a day for this many searches, all users together.

    Searches come at random times, spread over active_hours. At any moment the instance is up if
    a search came in the last EMBED_IDLE_MINUTES, which happens with probability 1 - e^(-rate x
    idle time) for random (Poisson) arrivals. Each search after a longer gap starts it again, and
    adds a cold start. One instance is enough: it takes 4 searches at once, ~0.3 s each.
    """
    if searches <= 0:
        return 0.0
    rate = searches / active_hours  # per hour
    idle = EMBED_IDLE_MINUTES / 60
    starts = searches * math.exp(-rate * idle)  # searches that find no instance up
    return active_hours * (1 - math.exp(-rate * idle)) + starts * EMBED_START_SECONDS / 3600


@dataclass(frozen=True)
class Day:
    """One simulated user's day: the requests they made, and how long the API spent on them."""

    requests: int  # API requests
    api_seconds: float  # summed time the API spent on them
    embeddings: int  # texts embedded on the GPU, one per search (a profile is saved once)
    page_views: int  # pages the frontend rendered (each calls the API once or more)
    frontend_seconds: float  # summed time the frontend spent rendering them
    gemini_dollars: float = 0.0  # Gemini calls, if the day made any


def embed_second(prices: Prices = LIST_PRICES) -> float:
    """What one second of an embed instance costs: its L4, vCPUs and memory (~$1.05 an hour)."""
    return (
        prices.l4_second
        + EMBED.vcpu * prices.instance_vcpu_second
        + EMBED.gib * prices.instance_gib_second
    )


def cost_per_user_day(
    day: Day, users: int, prices: Prices = LIST_PRICES, active_hours: float = ACTIVE_HOURS
) -> dict[str, float]:
    """Each part of one user's daily cost, in dollars, and their total, when `users` people each
    have this day. embed's instance time and the daily run are shared between them."""

    def run(seconds: float, service: Service) -> float:  # Cloud Run time for that many seconds
        return seconds * (service.vcpu * prices.vcpu_second + service.gib * prices.gib_second)

    searches_hours = embed_hours(day.embeddings * users, active_hours)
    # The daily run: embedding, then the idle minutes, after a cold start. Counted apart from the
    # searches' hours, as if it never overlapped them: an upper bound.
    index_hours = (DAILY_INDEX_MINUTES + EMBED_IDLE_MINUTES) / 60 + EMBED_START_SECONDS / 3600
    parts = {
        "api": run(day.api_seconds, API) + day.requests * prices.per_request,
        "frontend": run(day.frontend_seconds, FRONTEND) + day.page_views * prices.per_request,
        "embed (searches)": searches_hours * 3600 * embed_second(prices) / users,
        "embed (daily run)": index_hours * 3600 * embed_second(prices) / users,
        "cloud sql": prices.cloud_sql_month / 30 / users,
        "gemini": day.gemini_dollars,
    }
    return parts | {"total": sum(parts.values())}
