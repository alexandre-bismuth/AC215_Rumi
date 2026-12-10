"""The load test's results table and the cost per user per day, from Locust's CSV.

    uv run python report.py results/run_stats.csv [--users 100]

The cost assumes a typical day (TYPICAL_DAY: what one researcher does on Rumi in a day), with each
request taking the mean time measured for its route.
"""

import argparse
import csv
from pathlib import Path

from cost import ACTIVE_HOURS, Day, cost_per_user_day

# What one researcher does in a day: open the front page twice, read 4 papers, vote on 3, search
# twice. Saving a profile happens once, at onboarding, so it isn't counted per day.
TYPICAL_DAY = {"/digest": 2, "/items/{id}": 4, "/feedback": 3, "/search": 2}
PAGES = {"/digest", "/items/{id}"}  # routes that are a page the frontend renders
EMBEDS = {"/search"}  # routes that embed a text on the GPU


def read_stats(path: Path) -> dict[str, dict]:
    """Locust's per-route rows (not its "Aggregated" row), by route name."""
    with path.open() as f:
        return {row["Name"]: row for row in csv.DictReader(f) if row["Name"] != "Aggregated"}


def table(stats: dict[str, dict]) -> str:
    """The results as a Markdown table: requests, failures, latency percentiles, throughput."""
    lines = [
        "| Route | Requests | Failed | p50 (ms) | p95 (ms) | p99 (ms) | Requests/s |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, row in sorted(stats.items()):
        lines.append(
            f"| `{row['Type']} {name}` | {row['Request Count']} | {row['Failure Count']} "
            f"| {row['50%']} | {row['95%']} | {row['99%']} | {float(row['Requests/s']):.1f} |"
        )
    return "\n".join(lines)


def typical_day(stats: dict[str, dict]) -> Day:
    """TYPICAL_DAY, timed with the mean latency measured for each route."""
    seconds = {name: float(stats[name]["Average Response Time"]) / 1000 for name in TYPICAL_DAY}
    api_seconds = sum(count * seconds[name] for name, count in TYPICAL_DAY.items())
    pages = {name: count for name, count in TYPICAL_DAY.items() if name in PAGES}
    return Day(
        requests=sum(TYPICAL_DAY.values()),
        api_seconds=api_seconds,
        embeddings=sum(count for name, count in TYPICAL_DAY.items() if name in EMBEDS),
        page_views=sum(pages.values()),
        # The frontend is busy while it waits for the API calls behind a page: an upper bound.
        frontend_seconds=sum(count * seconds[name] for name, count in pages.items()),
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("stats", type=Path, help="Locust's <prefix>_stats.csv")
    p.add_argument("--users", type=int, default=100, help="users sharing the fixed costs")
    p.add_argument("--active-hours", type=float, default=ACTIVE_HOURS,
                   help="hours of the day their searches are spread over")  # fmt: skip
    args = p.parse_args()

    stats = read_stats(args.stats)
    print(table(stats))
    if missing := set(TYPICAL_DAY) - set(stats):
        print(f"\nNo cost: this run has no {', '.join(sorted(missing))} (run the whole day)")
        return
    print(f"\nCost per user per day, {args.users} users searching over {args.active_hours:g} h, "
          f"typical day {TYPICAL_DAY}:\n")  # fmt: skip
    day = typical_day(stats)
    for part, dollars in cost_per_user_day(day, args.users, active_hours=args.active_hours).items():
        print(f"  {part:<18} ${dollars:.6f}")


if __name__ == "__main__":
    main()
