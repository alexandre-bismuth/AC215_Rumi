# monitoring

Rumi's Cloud Monitoring setup, kept as code: the **Rumi** dashboard ([`dashboard.json`](dashboard.json)), two alerts ([`alerts.json`](alerts.json)), and the email addresses they go to. What it shows and why: [`docs/monitoring.md`](../../docs/monitoring.md).

## Apply

Needs `gcloud auth application-default login`. Creates what is missing and updates the rest; running it again changes nothing.

```bash
cd src/monitoring
uv run python apply.py                       # emails from internal-docs/progress/alert-emails.txt
uv run python apply.py --emails my-list.txt  # or your own list, one address per line
```

To change the dashboard or an alert, edit the JSON and apply again. An edit made in the console is overwritten at the next apply.
