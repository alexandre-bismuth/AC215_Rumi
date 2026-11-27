#!/usr/bin/env bash
# Run once, by a project owner, after making Rumi's Slack app (README.md): asks for its
# OAuth client id and secret (not shown as you paste it) and stores them (store.sh).
set -euo pipefail
cd "$(dirname "$0")"
read -rp "Slack Client ID: " ID
read -rsp "Slack Client Secret (hidden): " SECRET && echo
[[ $ID =~ ^[A-Za-z0-9._-]+$ && $SECRET =~ ^[A-Za-z0-9._-]+$ ]] || { echo "That doesn't look like an id and a secret." >&2; exit 1; }
printf '{"client_id": "%s", "client_secret": "%s"}' "$ID" "$SECRET" | ./store.sh slack
