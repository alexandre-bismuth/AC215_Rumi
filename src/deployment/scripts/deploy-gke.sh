#!/usr/bin/env bash
# Deploy Rumi onto the GKE cluster (deploy_k8s) with what the live Cloud Run services run: the same
# images, and the API's settings except the few that differ here (k8s/gke/settings.yaml). Run by
# .github/workflows/deploy-gke.yml after each deploy to Cloud Run, and by hand:
#   src/deployment/scripts/deploy-gke.sh           deploy, then load https://getrumi.me/
#   src/deployment/scripts/deploy-gke.sh --print   print the manifests instead; changes nothing
# Needs gcloud signed in with access to the cluster and to read the Cloud Run services, and jq,
# kubectl and gke-gcloud-auth-plugin (README.md, "On GKE").
set -euo pipefail
deployment="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
project=rumi-ac215
region=us-east4
zone=us-east4-a # where deploy_k8s puts the cluster
cluster=rumi
domain=getrumi.me

# What Cloud Run runs: each service's image, and the API's plain settings. Not its secrets, which the
# cluster reads from Secret Manager itself (k8s/gke/api.yaml), nor the two it sets itself.
describe() { gcloud run services describe "$1" --region "${region}" --project "${project}" --format json; }
api="$(describe api)"
frontend="$(describe frontend)"
image() {
    local ref
    ref="$(jq -er '.spec.template.spec.containers[0].image' <<<"$1")"
    [[ "${ref}" =~ ^[^@]+:[^:/@]+$ ]] || { echo "Expected an image with a tag, got ${ref}" >&2; exit 1; }
    echo "${ref}"
}
api_image="$(image "${api}")"
frontend_image="$(image "${frontend}")"

# One deploy's overlay: k8s/gke plus the above. Inside this folder, since kustomize only takes a
# relative path to k8s/gke; deleted when the script ends.
mkdir -p "${deployment}/.local"
overlay="$(mktemp -d "${deployment}/.local/gke.XXXXXX")"
trap 'rm -rf "${overlay}"' EXIT
jq -r '.spec.template.spec.containers[0].env[]
       | select(.value != null and .name != "DATABASE_URL" and .name != "APP_URL")
       | "\(.name)=\(.value)"' <<<"${api}" >"${overlay}/api.env"
key="$(jq -r '.spec.template.spec.containers[0].env[] | select(.name == "FIREBASE_API_KEY") | .value' <<<"${frontend}")"
# Without the key, sign-in is off, and the API requires one: nobody could use the app.
[[ -n "${key}" ]] || { echo "The Cloud Run frontend has no FIREBASE_API_KEY" >&2; exit 1; }
echo "FIREBASE_API_KEY=${key}" >"${overlay}/frontend.env"
# A fingerprint of the copied settings on the pods: when they change, the pods are replaced, since a
# running pod never reads its settings again.
settings="$(cat "${overlay}/api.env" "${overlay}/frontend.env" | shasum -a 256 | cut -c 1-16)"
cat >"${overlay}/kustomization.yaml" <<YAML
# Made by scripts/deploy-gke.sh for one deploy.
namespace: rumi # for the Secret made below; ../../k8s/gke's objects already have it
resources: [../../k8s/gke]
images:
  - { name: rumi-api, newName: ${api_image%:*}, newTag: "${api_image##*:}" }
  - { name: rumi-frontend, newName: ${frontend_image%:*}, newTag: "${frontend_image##*:}" }
configMapGenerator:
  - { name: api-config, behavior: merge, envs: [api.env] }
secretGenerator:
  - { name: frontend-firebase, envs: [frontend.env] }
generatorOptions:
  disableNameSuffixHash: true # the Deployments refer to these exact names
patches:
  - target: { kind: Deployment }
    patch: |
      - { op: add, path: /spec/template/metadata/annotations, value: { rumi/settings: "${settings}" } }
YAML

if [[ "${1:-}" == --print ]]; then
    kubectl kustomize "${overlay}"
    exit
fi

# Always this cluster's context, never whatever kubectl last pointed at
gcloud container clusters get-credentials "${cluster}" --zone "${zone}" --project "${project}"
k() { kubectl --context "gke_${project}_${zone}_${cluster}" "$@"; }
k apply -k "${overlay}"
k -n rumi rollout status deployment/api --timeout=600s
k -n rumi rollout status deployment/frontend --timeout=600s
k -n rumi wait gateway/rumi --for=condition=Programmed --timeout=900s

# The home page through the load balancer, as a visitor gets it (--resolve: whatever the DNS says).
# A new load balancer can take a few minutes more to answer.
ip="$(k -n rumi get gateway rumi -o jsonpath='{.status.addresses[0].value}')"
curl -fsS --retry 20 --retry-delay 15 --retry-all-errors --max-time 30 -o /dev/null \
    --resolve "${domain}:443:${ip}" "https://${domain}/"
echo "Deployed ${api_image##*/} and ${frontend_image##*/}: https://${domain} (load balancer ${ip})"
