"""Cost per user per day, the proposal's second metric, from a load test's request counts.

    cost = API time + frontend time + GPU time for embeddings + Cloud SQL's daily share + Gemini

- Cloud Run bills a service only while it handles requests (request-based billing), per vCPU-second
  and GiB-second. Counting each request's own time is an upper bound: requests that overlap on one
  instance share its time.
- embed runs on a GPU, billed per second while an instance runs. Each search or profile save embeds
  one text, ~0.3 s of GPU time when warm (measured on the L4). A cold start (41–47 s) is billed too.
- Cloud SQL costs the same whatever the traffic, so each user carries its daily cost divided by the
  number of users.

Prices are inputs (Prices): change them in one place when Google's change.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Prices:
    """US dollars. Cloud Run's list prices in us-east4 (request-based billing): check them against
    https://cloud.google.com/run/pricing, which couldn't be read when this was written."""

    vcpu_second: float = 0.000024
    gib_second: float = 0.0000025
    per_request: float = 0.0000004  # $0.40 per million requests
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
EMBED_GPU_SECONDS = 0.3  # per text embedded, warm, on the L4 (measured 0.2–0.7 s)


@dataclass(frozen=True)
class Day:
    """One simulated user's day: the requests they made, and how long the API spent on them."""

    requests: int  # API requests
    api_seconds: float  # summed time the API spent on them
    embeddings: int  # texts embedded on the GPU: one per search and per profile saved
    page_views: int  # pages the frontend rendered (each calls the API once or more)
    frontend_seconds: float  # summed time the frontend spent rendering them
    gemini_dollars: float = 0.0  # Gemini calls, if the day made any


def cost_per_user_day(day: Day, users: int, prices: Prices = LIST_PRICES) -> dict[str, float]:
    """Each part of one user's daily cost, in dollars, and their total."""

    def run(seconds: float, service: Service) -> float:  # Cloud Run time for that many seconds
        return seconds * (service.vcpu * prices.vcpu_second + service.gib * prices.gib_second)

    parts = {
        "api": run(day.api_seconds, API) + day.requests * prices.per_request,
        "frontend": run(day.frontend_seconds, FRONTEND) + day.page_views * prices.per_request,
        "embed (GPU)": day.embeddings * EMBED_GPU_SECONDS * prices.l4_second,
        "cloud sql": prices.cloud_sql_month / 30 / users,
        "gemini": day.gemini_dollars,
    }
    return parts | {"total": sum(parts.values())}
