"""Creates or updates Rumi's monitoring: the email channels, the dashboard, the uptime check, the
alerts.

Safe to re-run: each is found by its name and updated in place, never duplicated.

    uv run python apply.py --emails ../../internal-docs/progress/alert-emails.txt
    uv run python apply.py --emails my-list.txt  # one address per line
"""

import argparse
import json
from pathlib import Path

import google.auth
from google.auth.transport.requests import AuthorizedSession
from requests import Response

PROJECT = "rumi-ac215"
API = f"https://monitoring.googleapis.com/v1/projects/{PROJECT}"  # dashboards
API3 = f"https://monitoring.googleapis.com/v3/projects/{PROJECT}"  # the rest
DASHBOARD = f"projects/{PROJECT}/dashboards/rumi"  # a fixed name, so re-running updates it
HERE = Path(__file__).parent


def checked(response: Response) -> dict:
    """The answer's JSON; stops with the API's error message if it answered an error."""
    if not response.ok:
        request = response.request
        raise SystemExit(f"{request.method} {request.url}: {response.status_code} {response.text}")
    return response.json()


def call(session: AuthorizedSession, method: str, url: str, **kwargs) -> dict:
    return checked(session.request(method, url, **kwargs))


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
        body = {**body, "name": DASHBOARD, "etag": checked(current)["etag"]}
        call(session, "PATCH", f"https://monitoring.googleapis.com/v1/{DASHBOARD}", json=body)
        print("dashboard updated")


def upsert(session: AuthorizedSession, collection: str, items: list[dict]) -> None:
    """Creates each item in a collection (alertPolicies, uptimeCheckConfigs), or replaces the one
    with the same display name."""
    existing = call(session, "GET", f"{API3}/{collection}").get(collection, [])
    by_name = {e["displayName"]: e["name"] for e in existing}
    for item in items:
        if item["displayName"] in by_name:
            url = f"https://monitoring.googleapis.com/v3/{by_name[item['displayName']]}"
            call(session, "PATCH", url, json=item)
            print(f"updated: {item['displayName']}")
        else:
            call(session, "POST", f"{API3}/{collection}", json=item)
            print(f"created: {item['displayName']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    # The team's list is in the private internal-docs repository, so it has no default here.
    parser.add_argument("--emails", type=Path, required=True, help="one address per line")
    emails = parser.parse_args().emails.read_text().split()

    credentials, _ = google.auth.default()  # gcloud auth application-default login
    session = AuthorizedSession(credentials)
    channel_names = channels(session, emails)
    dashboard(session)
    upsert(session, "uptimeCheckConfigs", json.loads((HERE / "uptime.json").read_text()))
    policies = json.loads((HERE / "alerts.json").read_text())
    for policy in policies:
        policy["notificationChannels"] = channel_names  # every alert emails the whole list
    upsert(session, "alertPolicies", policies)
    print(f"https://console.cloud.google.com/monitoring/dashboards/builder/rumi?project={PROJECT}")


if __name__ == "__main__":
    main()
