#!/usr/bin/env bash
# Sets up Rumi's GitHub, Notion and Slack apps in one go (README.md): for each, it opens the page
# to click through, says what to do there, then stores the keys in Secret Manager (store.sh).
# A provider already set up is skipped. Run by a project owner, from anywhere:
#   bash src/api/oauth-apps/setup.sh
# Nothing to deploy by hand afterwards: the next deploy of the api (when beta/finish reaches main)
# offers each app set up here.
set -euo pipefail
cd "$(dirname "$0")"
P=rumi-ac215
APP=https://frontend-924630456969.us-east4.run.app

gcloud secrets list --project $P --limit 1 >/dev/null 2>&1 ||
  { echo "gcloud can't reach $P: run 'gcloud auth login' first, then this again." >&2; exit 1; }
done_already() {
  gcloud secrets versions describe latest --secret "rumi-$1-oauth" --project $P >/dev/null 2>&1 &&
    echo "$2: already set up, skipped."
}
pause() { read -rp "$1 Then press Enter. " _ </dev/tty; }

echo "== 1 of 3: GitHub =="
done_already github GitHub || python3 github.py

echo
echo "== 2 of 3: Notion =="
if ! done_already notion Notion; then
  cat <<EOF
On the page that opens, choose "New integration", then fill in:
  Type:            Public
  Name:            Rumi
  Website:         $APP
  Privacy policy:  $APP/privacy
  Terms of use:    $APP/terms
  Redirect URIs:   $APP/connect/notion/callback
                   http://localhost:3000/connect/notion/callback
  Capabilities:    Read content only, and "No user information"
Save, then open its Configuration tab: it shows the OAuth client ID and secret.
EOF
  open https://www.notion.so/profile/integrations
  pause "Create it."
  ./notion.sh
fi

echo
echo "== 3 of 3: Slack =="
if ! done_already slack Slack; then
  # Slack's page to create an app, filled in with slack-manifest.yaml.
  MANIFEST=$(python3 -c 'import sys, urllib.parse; print(urllib.parse.quote(open("slack-manifest.yaml").read()))')
  cat <<EOF
On the page that opens, pick a workspace and create the app (its settings are filled in from
slack-manifest.yaml; if they aren't, choose "From a manifest" and paste that file).
If Slack refuses the http://localhost redirect URL, delete that line and go on.
Then:
  - Manage Distribution: "Activate Public Distribution".
  - Basic Information: it shows the Client ID and Client Secret.
EOF
  open "https://api.slack.com/apps?new_app=1&manifest_yaml=$MANIFEST"
  pause "Create it."
  ./slack.sh
fi

echo
echo "All set. The next deploy of the api offers each app set up here."
