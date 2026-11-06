"""Creates or updates Rumi's monitoring (ADR 0025): the email channels, the dashboard, the alerts.

Safe to re-run: each is found by its name and updated in place, never duplicated.

    uv run python apply.py                       # emails from ../../internal-docs/progress/alert-emails.txt
    uv run python apply.py --emails my-list.txt  # one address per line
"""

import argparse
import json
from pathlib import Path

import google.auth
from google.auth.transport.requests import AuthorizedSession

PROJECT = "rumi-ac215"
API = f"https://monitoring.googleapis.com/v1/projects/{PROJECT}"  # dashboards
API3 = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"  # channels and alerts
DASHBOARD = f"projects/{PROJECT}/dashboards/rumi"  # a fixed name, so re-running updates it
HERE = Path(__file__).parent


def call(session: AuthorizedSession, method: str, url: str, **kwargs) -> dict:
    response = session.request(method, url, **kwargs)
    if not response.ok:
        raise SystemExit(f"{method} {url}: {response.status_code} {response.text}")
    return response.json()


def channels(session: AuthorizedSession, emails: list[str]) -> list[str]:
    """One email channel per address, created if missing; returns their names."""
    existing = call(session, "GET", f"{API3}/notificationChannels").get("notificationChannels", [])
    by_email = {c["labels"].get("email_address"): c["name"] for c in existing}
    names = []
    for email in emails:
        if email not in by_email:
            body = {"type": "email", "displayName": email, "labels": {"email_address": email}}
            created = call(session, "POST", f"{API3}/notificationChannels", json=body)
            by_email[email] = created["name"]
            print(f"channel created: {email}")
        names.append(by_email[email])
    return names


def dashboard(session: AuthorizedSession) -> None:
    body = json.loads((HERE / "dashboard.json").read_text())
    current = session.get(f"https://monitoring.googleapis.com/v1/{DASHBOARD}")
    if current.status_code == 404:
        call(session, "POST", f"{API}/dashboards", json={**body, "name": DASHBOARD})
        print("dashboard created")
    else:  # the etag guards against overwriting someone's edit made since we read it
        body = {**body, "name": DASHBOARD, "etag": current.json()["etag"]}
        call(session, "PATCH", f"https://monitoring.googleapis.com/v1/{DASHBOARD}", json=body)
        print("dashboard updated")


def alerts(session: AuthorizedSession, channel_names: list[str]) -> None:
    existing = call(session, "GET", f"{API3}/alertPolicies").get("alertPolicies", [])
    by_name = {p["displayName"]: p["name"] for p in existing}
    for policy in json.loads((HERE / "alerts.json").read_text()):
        policy["notificationChannels"] = channel_names
        if policy["displayName"] in by_name:
            url = f"https://monitoring.googleapis.com/v3/{by_name[policy['displayName']]}"
            call(session, "PATCH", url, json=policy)
            print(f"alert updated: {policy['displayName']}")
        else:
            call(session, "POST", f"{API3}/alertPolicies", json=policy)
            print(f"alert created: {policy['displayName']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    default = HERE / "../../internal-docs/progress/alert-emails.txt"
    parser.add_argument("--emails", type=Path, default=default, help="one address per line")
    emails = parser.parse_args().emails.read_text().split()

    credentials, _ = google.auth.default()  # gcloud auth application-default login
    session = AuthorizedSession(credentials)
    channel_names = channels(session, emails)
    dashboard(session)
    alerts(session, channel_names)
    print(f"https://console.cloud.google.com/monitoring/dashboards/builder/rumi?project={PROJECT}")


if __name__ == "__main__":
    main()
