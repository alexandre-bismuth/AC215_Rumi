#!/usr/bin/env bash
# Run the load test headless, then print the results table and the cost per user per day.
#   ./run.sh                                     20 users for 3 min against make app's API
#   ./run.sh 50 5m http://localhost:9000 search  50 users, 5 min, /search only (tag "search")
set -euo pipefail
cd "$(dirname "$0")"
users="${1:-20}"
duration="${2:-3m}"
host="${3:-http://localhost:9000}"
tags="${4:-day}" # "day": the whole scripted day; "search": POST /search only
mkdir -p results
uv run locust -f locustfile.py --headless --users "${users}" --spawn-rate 5 --run-time "${duration}" \
    --host "${host}" --tags "${tags}" --csv "results/${tags}" --only-summary
uv run python report.py "results/${tags}_stats.csv"
