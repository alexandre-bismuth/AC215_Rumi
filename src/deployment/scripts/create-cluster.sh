#!/usr/bin/env bash
# Create the local Kubernetes cluster and what the autoscaler needs. Needs Docker and kind (README.md).
#   src/deployment/scripts/create-cluster.sh
set -euo pipefail
cd "$(dirname -- "${BASH_SOURCE[0]}")/.."
cluster=rumi
context="kind-${cluster}"
metrics_server=v0.9.1

kind create cluster --name "${cluster}" --config kind.yaml --wait 180s

# metrics-server measures each pod's CPU for the autoscaler. kind's nodes use self-signed
# certificates, which is what --kubelet-insecure-tls is for; a cloud cluster has its own.
kubectl --context "${context}" apply -f "https://github.com/kubernetes-sigs/metrics-server/releases/download/${metrics_server}/components.yaml"
kubectl --context "${context}" -n kube-system patch deployment metrics-server --type=json \
    -p '[{"op":"add","path":"/spec/template/spec/containers/0/args/-","value":"--kubelet-insecure-tls"}]'
kubectl --context "${context}" -n kube-system rollout status deployment/metrics-server --timeout=180s

# The README's kubectl commands then work on this cluster and namespace without more flags.
kubectl --context "${context}" apply -f k8s/base/namespace.yaml
kubectl config use-context "${context}"
kubectl config set-context --current --namespace=rumi

kubectl get nodes
