#!/usr/bin/env bash
# Build embed's image with one model and deploy it to Cloud Run. Run from the repo root by
# .github/workflows/deploy-embed.yml (the served model, live) and promote.yml (a new model, as a
# revision with no traffic), so both deploy with the same settings.
#
#   src/embed/deploy.sh [more gcloud run deploy flags, e.g. --no-traffic --tag next]
#
# Reads from the environment: SHA (the commit, the image's tag) and the model, as
# src/pipeline/served.py prints it: EMBED_MODEL, EMBED_MODEL_REVISION, MODEL_URI (empty for the
# base model, which the image downloads itself) and MODEL_VERSION.
set -euo pipefail

IMG=us-east4-docker.pkg.dev/rumi-ac215/rumi/embed
TAG=$SHA
if [[ -n "${MODEL_URI:-}" ]]; then
  # A fine-tuned model: copied into the build folder (git ignores it), then into the image.
  rm -rf src/embed/model
  gcloud storage cp -r "$MODEL_URI" src/embed/
  TAG=$SHA-v${MODEL_VERSION:-}
fi
docker build -f src/embed/Dockerfile --build-arg GIT_COMMIT="$SHA" \
  --build-arg EMBED_MODEL="$EMBED_MODEL" --build-arg EMBED_MODEL_REVISION="$EMBED_MODEL_REVISION" \
  -t "$IMG:$TAG" src
docker push "$IMG:$TAG"

# It runs as rumi-embed, an account with no roles (embed reads nothing from GCP), once
# src/embed/service_account.sh created it.
SA=rumi-embed@rumi-ac215.iam.gserviceaccount.com
ACCOUNT=()
if gcloud iam service-accounts describe $SA --project rumi-ac215 > /dev/null 2>&1; then
  ACCOUNT=(--service-account $SA)
else
  echo "::warning::$SA doesn't exist yet: embed keeps its account (src/embed/service_account.sh)"
fi
# Same settings as README, "Deploy to Cloud Run".
gcloud run deploy embed --image "$IMG:$TAG" --region us-east4 --project rumi-ac215 ${ACCOUNT[@]+"${ACCOUNT[@]}"} \
  --gpu 1 --gpu-type nvidia-l4 --no-gpu-zonal-redundancy \
  --cpu 4 --memory 16Gi --max-instances 3 --min-instances 0 --no-cpu-throttling \
  --concurrency 4 --timeout 600 --port 8080 --no-allow-unauthenticated \
  --set-env-vars EMBED_BATCH_SIZE=16 "$@"
# A deploy with --no-traffic (a promotion, or its dry run) pins the traffic to one revision, and
# later deploys would then be built but not served: a live deploy takes the traffic back.
if [[ " $* " != *" --no-traffic "* ]]; then
  gcloud run services update-traffic embed --region us-east4 --project rumi-ac215 --to-latest
fi
