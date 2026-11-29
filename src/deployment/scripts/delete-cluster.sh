#!/usr/bin/env bash
# Delete the local cluster, its database included, and free the laptop's CPU and memory. Nothing on
# GCP is touched.
#   src/deployment/scripts/delete-cluster.sh
set -euo pipefail
kind delete cluster --name rumi
