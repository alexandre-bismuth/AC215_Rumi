# monitoring

Rumi's Cloud Monitoring setup, kept as code: the **Rumi** dashboard ([`dashboard.json`](dashboard.json)), an uptime check on the home page ([`uptime.json`](uptime.json)), eleven alerts ([`alerts.json`](alerts.json)), and the email addresses they go to. What it shows and why: [`docs/monitoring.md`](../../docs/monitoring.md).

## Apply

Needs `gcloud auth application-default login`. Creates what is missing and updates the rest; running it again changes nothing.

```bash
cd src/monitoring
uv run python apply.py --emails ../../internal-docs/progress/alert-emails.txt  # the team's list (private repo)
uv run python apply.py --emails my-list.txt                                    # or your own, one address per line
uv run pytest                                                                  # tests
```

To change the dashboard, the uptime check or an alert, edit the JSON and apply again. An edit made in the console is overwritten at the next apply.

## Budget

[`budget.sh`](budget.sh) creates the $50 monthly budget on a billing account (Billing Account Administrator only). Run it again whenever the project moves to another billing account.
