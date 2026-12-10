#!/usr/bin/env bash
# Take the GKE cluster down without leaving anything that bills: Rumi's objects first, so GKE deletes
# the Gateway's load balancer, then the cluster and its network (deploy_k8s). Destroying the cluster
# with the Gateway still in it can leave load balancer parts behind, holding the address and billing.
# The address and the certificate (deploy_base) stay, so getrumi.me's DNS records stay right:
#   src/deployment/scripts/destroy-gke.sh
# To remove those too, afterwards: cd src/deployment/deploy_base && pulumi destroy --stack prod
set -euo pipefail
deployment="$(cd "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
project=rumi-ac215
zone=us-east4-a
cluster=rumi
export PULUMI_CONFIG_PASSPHRASE="${PULUMI_CONFIG_PASSPHRASE-}" # no secrets in the stacks (README.md)

gcloud container clusters get-credentials "${cluster}" --zone "${zone}" --project "${project}"
kubectl --context "gke_${project}_${zone}_${cluster}" delete namespace rumi --ignore-not-found \
    --wait=true --timeout=900s

ip="$(gcloud compute addresses describe rumi-gateway-ip --global --project "${project}" --format 'value(address)')"
echo "Waiting for the load balancer to let go of ${ip}..."
rules=""
for _ in $(seq 1 60); do
    rules="$(gcloud compute forwarding-rules list --global --project "${project}" \
        --filter "IPAddress=${ip}" --format 'value(name)')"
    [[ -z "${rules}" ]] && break
    sleep 10
done
if [[ -n "${rules}" ]]; then
    echo "The load balancer still holds ${ip} (${rules}); not destroying the cluster yet." >&2
    exit 1
fi

(cd "${deployment}/deploy_k8s" && pulumi destroy --stack prod --yes)
echo "Cluster destroyed. The address and the certificate remain (deploy_base)."
