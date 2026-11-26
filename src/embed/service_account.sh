#!/usr/bin/env bash
# Run once, by a project owner, before the next embed deploy: creates rumi-embed, the account embed
# runs as (deploy-embed.yml), with no roles: embed reads nothing from GCP, its model is in the image.
# Then lets github-deploy deploy embed as it. Safe to run again.
set -euo pipefail
P=rumi-ac215
SA=rumi-embed@$P.iam.gserviceaccount.com

gcloud iam service-accounts describe $SA --project $P >/dev/null 2>&1 ||
  gcloud iam service-accounts create rumi-embed --project $P --display-name "Rumi embed (Cloud Run), no roles"
gcloud iam service-accounts add-iam-policy-binding $SA --project $P \
  --member serviceAccount:github-deploy@$P.iam.gserviceaccount.com --role roles/iam.serviceAccountUser
