#!/usr/bin/env bash
# Build Rumi's images, copy them into the kind cluster's nodes and start the app.
#   src/deployment/scripts/deploy.sh                    (after create-cluster.sh)
#   SEARCH_MODE=mock src/deployment/scripts/deploy.sh   example papers instead of live search
set -euo pipefail
deployment=$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
repo=$(cd "${deployment}/../.." && pwd)
secrets=$(cd "${repo}/.." && pwd)/secrets # outside the repository, as for make app
cluster=rumi
k() { kubectl --context "kind-${cluster}" -n rumi "$@"; }

cd "${repo}"
make setup # .env, ../secrets/postgres_password and the example day, each made only if missing
commit=$(git rev-parse --short HEAD)
[[ -z "$(git status --porcelain)" ]] || commit="${commit}-dirty"

# image <name> <docker build arguments>: build it on this laptop, then copy it into every node,
# so the cluster needs no image registry.
image() {
    local name=$1
    shift
    docker build -t "${name}:local" "$@"
    kind load docker-image "${name}:local" --name "${cluster}"
}
image rumi-db -f src/deployment/db/Dockerfile data/example-day
image rumi-api --build-arg GIT_COMMIT="${commit}" -f src/api/Dockerfile src
image rumi-frontend src/frontend

# The keys become a Secret in the cluster, never a file in the repository. Without the key to the
# embedding service, the API shows example papers.
files=(--from-file=postgres_password="${secrets}/postgres_password")
mode=mock
if [[ -f "${secrets}/embed-invoker.json" ]]; then
    files+=(--from-file=embed-invoker.json="${secrets}/embed-invoker.json")
    mode=live
else
    echo "No ${secrets}/embed-invoker.json: the API shows example papers (SEARCH_MODE=mock)."
fi
k apply -f "${deployment}/k8s/base/namespace.yaml"
k create secret generic rumi-secrets "${files[@]}" --dry-run=client -o yaml | k apply -f -
k create configmap api-mode --from-literal=SEARCH_MODE="${SEARCH_MODE:-${mode}}" \
    --dry-run=client -o yaml | k apply -f -

existing=$(k get deployment api -o name 2>/dev/null || true)
k apply -k "${deployment}/k8s/kind"
if [[ -n "${existing}" ]]; then
    # Same tag, new images or settings: replace the pods, one at a time.
    k rollout restart deployment/api deployment/frontend
fi
k rollout status statefulset/db --timeout=600s # the first time, Postgres loads the example day
k rollout status deployment/api --timeout=300s
k rollout status deployment/frontend --timeout=300s

cat <<MSG

Rumi on kind-${cluster}: http://localhost:8080 (the API's routes: http://localhost:9090/docs)
  Watch:  while true; do clear; date +%T; kubectl get hpa,pods; sleep 2; done
  Load:   src/deployment/scripts/load.sh 30000 16
MSG
