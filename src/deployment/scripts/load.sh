#!/usr/bin/env bash
# Keep the API busy so the autoscaler adds pods: front-page requests (GET /digest), as if many people
# opened Rumi at once. Each one ranks the day's papers against the profile in Postgres. The profile
# is embedded once, before the load, so the load never reaches the GPU service, and no request calls
# Gemini (the cluster has no Gemini key).
#   src/deployment/scripts/load.sh 30000 16                          30,000 requests, 16 at a time
#   src/deployment/scripts/load.sh 30000 16 http://localhost:9000    the same on make app
set -euo pipefail
requests="${1:?How many requests?}"
parallel="${2:-16}"
api="${3:-http://localhost:9090}"
results=$(mktemp)
trap 'rm -f "${results}"' EXIT

# The development user's profile, so the front page has papers to rank.
curl -fsS -o /dev/null -X POST "${api}/profile" -H 'Content-Type: application/json' \
    -d '{"interests": "Retrieval-augmented generation and evaluating large language models", "weekly_email": false}'

echo "Sending ${requests} front-page requests to ${api}/digest, ${parallel} at a time..."
start=${SECONDS}
seq "${requests}" | xargs -P "${parallel}" -I{} \
    curl -s -o /dev/null -m 60 -w '%{http_code} %{time_total}\n' "${api}/digest" \
    >"${results}" || true # a failed request is counted below, not a reason to stop
seconds=$((SECONDS - start))

ok=$(awk '$1 == 200' "${results}" | wc -l | tr -d ' ')
failed=$((requests - ok))
p95=$(awk '$1 == 200 { print $2 }' "${results}" | sort -n |
    awk '{ t[NR] = $1 } END { print NR ? t[int(NR * 0.95 + 0.5)] : "-" }')
echo "${ok} of ${requests} OK in ${seconds} s, 95% within ${p95} s"
if ((failed > 0)); then
    echo "Failed:"
    awk '$1 != 200 { print "  HTTP " $1 }' "${results}" | sort | uniq -c
fi
((failed == 0))
