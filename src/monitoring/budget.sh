#!/usr/bin/env bash
# Rumi's budget: $50 a month for rumi-ac215, counted before credits (with them the cost stays $0 and
# no email would ever go out), emailing the billing account's admins at 50% and 100%.
# A budget belongs to the billing account, not the project: run this again on the new account when
# the project moves to another one. Needs Billing Account Administrator. Safe to run again.
#
#   ./budget.sh BILLING_ACCOUNT_ID    # gcloud billing accounts list
set -euo pipefail
BILLING=$1
NAME="Rumi (rumi-ac215)"

if [ -n "$(gcloud billing budgets list --billing-account "$BILLING" --filter "displayName='$NAME'" --format 'value(name)')" ]; then
  echo "$NAME already exists on this billing account"
  exit 0
fi
gcloud billing budgets create --billing-account "$BILLING" --display-name "$NAME" \
  --budget-amount 50USD --calendar-period month --filter-projects projects/rumi-ac215 \
  --credit-types-treatment exclude-all-credits --threshold-rule percent=0.5 --threshold-rule percent=1.0
