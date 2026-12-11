import json

import apply
import pytest
import requests


def response(method: str, url: str, status: int = 200, body: dict | None = None):
    answer = requests.Response()
    answer.status_code = status
    answer._content = json.dumps(body or {}).encode()
    answer.request = requests.Request(method, url).prepare()
    return answer


class FakeSession:
    """Answers each (method, url) as told, 200 with {} otherwise, and records every call."""

    def __init__(self, answers: dict):
        self.answers = answers
        self.calls = []

    def request(self, method: str, url: str, json: dict | None = None):
        self.calls.append((method, url, json))
        return response(method, url, *self.answers.get((method, url), (200, {})))

    def get(self, url: str):
        return self.request("GET", url)


def test_the_json_files_load_and_every_alert_has_a_runbook():
    for name in ["alerts.json", "dashboard.json", "uptime.json"]:
        json.loads((apply.HERE / name).read_text())
    for policy in json.loads((apply.HERE / "alerts.json").read_text()):
        assert policy["conditions"] and policy["documentation"]["content"]


def test_every_alert_fits_monitorings_limits():
    """Limits the API checks only when it is applied: an alert past one stops apply.py there.
    docs.cloud.google.com/monitoring/alerts/concepts-indepth; 23h30m is the API's own answer."""
    for policy in json.loads((apply.HERE / "alerts.json").read_text()):
        for condition in policy["conditions"]:
            for kind in ["conditionThreshold", "conditionAbsent"]:
                c = condition.get(kind, {})
                window = max(
                    [int(a["alignmentPeriod"][:-1]) for a in c.get("aggregations", [])] or [0]
                )
                duration = int(c.get("duration", "0s")[:-1])
                assert window <= 25 * 3600 and duration % 60 == 0, policy["displayName"]
                if kind == "conditionAbsent":
                    assert duration <= 23.5 * 3600 and window + duration <= 25 * 3600
                if "evaluationMissingData" in c:
                    assert duration >= 60, policy["displayName"]


def test_the_site_down_alert_watches_the_uptime_checks_host():
    host = json.loads((apply.HERE / "uptime.json").read_text())[0]["monitoredResource"]["labels"]
    alerts = {p["displayName"]: p for p in json.loads((apply.HERE / "alerts.json").read_text())}
    condition = alerts["Rumi: site down"]["conditions"][0]["conditionThreshold"]
    assert f'resource.label.host="{host["host"]}"' in condition["filter"]


def test_an_error_stops_with_the_apis_message_instead_of_a_key_error():
    url = f"https://monitoring.googleapis.com/v1/{apply.DASHBOARD}"
    session = FakeSession({("GET", url): (403, {"error": "denied"})})
    with pytest.raises(SystemExit, match="GET .* 403 .*denied"):
        apply.dashboard(session)


def test_the_dashboard_is_updated_with_its_etag():
    url = f"https://monitoring.googleapis.com/v1/{apply.DASHBOARD}"
    session = FakeSession({("GET", url): (200, {"etag": "e1"})})
    apply.dashboard(session)
    method, _, body = session.calls[-1]
    assert method == "PATCH" and body["etag"] == "e1"


def test_upsert_creates_what_is_missing_and_replaces_the_rest():
    listed = {"alertPolicies": [{"displayName": "old", "name": "projects/p/alertPolicies/1"}]}
    session = FakeSession({("GET", f"{apply.API3}/alertPolicies"): (200, listed)})
    apply.upsert(session, "alertPolicies", [{"displayName": "old"}, {"displayName": "new"}])
    assert session.calls[1][:2] == (
        "PATCH",
        "https://monitoring.googleapis.com/v3/projects/p/alertPolicies/1",
    )
    assert session.calls[2][:2] == ("POST", f"{apply.API3}/alertPolicies")


def test_an_email_channel_is_created_only_once():
    listed = {"notificationChannels": [{"name": "c1", "labels": {"email_address": "a@x.org"}}]}
    url = f"{apply.API3}/notificationChannels"
    session = FakeSession({("GET", url): (200, listed), ("POST", url): (200, {"name": "c2"})})
    assert apply.channels(session, ["a@x.org", "b@x.org"]) == ["c1", "c2"]
    assert [c[0] for c in session.calls] == ["GET", "POST"]


def test_a_missing_dashboard_is_created_under_its_fixed_name():
    url = f"https://monitoring.googleapis.com/v1/{apply.DASHBOARD}"
    session = FakeSession({("GET", url): (404, {})})
    apply.dashboard(session)
    method, posted_to, body = session.calls[-1]
    assert (method, posted_to) == ("POST", f"{apply.API}/dashboards")
    assert body["name"] == apply.DASHBOARD and "etag" not in body


def test_a_run_emails_every_alert_to_the_whole_list(tmp_path, monkeypatch):
    """main() end to end on a fake API: channels first, then the dashboard, the uptime check and
    the alerts, each alert sent to every address in the file."""
    emails = tmp_path / "emails.txt"
    emails.write_text("a@x.org\nb@x.org\n")
    channels_url = f"{apply.API3}/notificationChannels"
    session = FakeSession(
        {
            ("POST", channels_url): (200, {"name": "projects/p/notificationChannels/new"}),
            ("GET", f"https://monitoring.googleapis.com/v1/{apply.DASHBOARD}"): (404, {}),
        }
    )
    monkeypatch.setattr(apply.google.auth, "default", lambda: ("credentials", "project"))
    monkeypatch.setattr(apply, "AuthorizedSession", lambda credentials: session)
    monkeypatch.setattr("sys.argv", ["apply.py", "--emails", str(emails)])

    apply.main()

    posts = [(url, body) for method, url, body in session.calls if method == "POST"]
    assert [url for url, _ in posts[:2]] == [channels_url, channels_url]
    assert posts[2][0] == f"{apply.API}/dashboards"
    uptime = [body for url, body in posts if url.endswith("/uptimeCheckConfigs")]
    alerts = [body for url, body in posts if url.endswith("/alertPolicies")]
    assert len(uptime) == len(json.loads((apply.HERE / "uptime.json").read_text()))
    assert len(alerts) == len(json.loads((apply.HERE / "alerts.json").read_text()))
    assert all(
        a["notificationChannels"] == ["projects/p/notificationChannels/new"] * 2 for a in alerts
    )
