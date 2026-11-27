#!/usr/bin/env bash
# Stores one provider's app settings (JSON on stdin: client id, client secret) in Secret Manager as
# rumi-<provider>-oauth, for the api (src/api/connect.py). Called by github.py, notion.sh and
# slack.sh; run by a project owner. Safe to run again: each run adds a new version.
# The value is never printed. The grants come before it, so a deploy only sees the secret once the
# api may read it.
set -euo pipefail
P=rumi-ac215
NAME=rumi-$1-oauth
VALUE=$(cat)

gcloud secrets describe "$NAME" --project $P >/dev/null 2>&1 ||
  gcloud secrets create "$NAME" --project $P --replication-policy user-managed --locations us-east4
# The api reads it, as the env var <PROVIDER>_OAUTH (deploy-app.yml).
gcloud secrets add-iam-policy-binding "$NAME" --project $P --condition None --quiet >/dev/null \
  --member serviceAccount:rumi-api@$P.iam.gserviceaccount.com --role roles/secretmanager.secretAccessor
# The deploy sees that it exists, not its value: it passes it to the api only then.
gcloud secrets add-iam-policy-binding "$NAME" --project $P --condition None --quiet >/dev/null \
  --member serviceAccount:github-deploy@$P.iam.gserviceaccount.com --role roles/secretmanager.viewer
printf '%s' "$VALUE" | gcloud secrets versions add "$NAME" --project $P --data-file=- >/dev/null
echo "Stored $NAME. The next deploy of the api offers it."

# make app reads the same JSON from ../secrets/<provider>-oauth.json.
read -rp "Also save it for make app on this laptop? [y/N] " LOCAL </dev/tty || LOCAL=n
if [[ $LOCAL == [yY]* ]]; then
  FILE="$(dirname "$0")/../../../../secrets/$1-oauth.json"
  (umask 077 && printf '%s' "$VALUE" > "$FILE")
  echo "Saved ${FILE#*/../../../../}."
fi
