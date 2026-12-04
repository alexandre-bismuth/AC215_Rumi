# Monitoring

Every Rumi service on GCP writes its logs to **Cloud Logging**, and its metrics to **Cloud Monitoring**, where a dashboard shows them and alerts email the team.

## What is logged

| Service | What you see |
|---|---|
| `embed` (Cloud Run) | One line per request (status, latency) and how many texts it embedded; errors |
| `api` (Cloud Run) | One line per request; `/search` timings |
| `frontend` (Cloud Run) | One line per request (status, latency) |
| Cloud SQL `rumi-db` | Database errors and maintenance |
| Training pipeline (Vertex AI) | Each step's output, and the run's progress in **Vertex AI > Pipelines** |

## Dashboard and alerts

The **Rumi** dashboard (**Monitoring > Dashboards > Rumi**) shows, for each Cloud Run service, requests by response class, latency (p50 and p95), instances, cold-start time and GPU use; Cloud SQL's CPU and connections; the training pipeline's runs; errors from any service; and open alerts.

An uptime check loads the home page every 5 minutes from 3 US locations. Eleven alerts email the team. Each email says what to do.

| Alert | Fires when |
|---|---|
| Server errors | 3 or more 5xx responses from one Cloud Run service within 10 minutes |
| Training pipeline failed | a Vertex AI pipeline run fails |
| Daily run failed | the morning's edition ends with a failed or skipped step (the workflow `daily-run`) |
| Daily run did not start | no run of the workflow `daily-run` has started for 24 h 30 min (about 8:40 am Eastern after a missed 8:03 start) |
| Site down | the home page fails its uptime check from 2 of the 3 locations for 10 minutes |
| Database down | Cloud SQL `rumi-db` is down for 5 minutes |
| Database connections near the limit | more than 20 of its 25 connections are open for 5 minutes |
| Memory near the limit | a Cloud Run service uses over 90% of its memory for 5 minutes |
| No instance available | Cloud Run refuses a request because every instance is busy (429) |
| Gemini access requested | a user asks for the invite-only Gemini features (one email an hour at most); an admin approves them on `/admin` |
| Weekly email run failed | a run of the `weekly-email` job fails: an email due was not sent |

Screenshots (last 7 days, 11/06): [traffic and latency](monitoring-dashboard/1-traffic-latency.jpg), [instances, GPU and Cloud SQL](monitoring-dashboard/2-instances-gpu-sql.jpg), [logs and alerts](monitoring-dashboard/3-logs-alerts.jpg).

There is no latency alert: `embed` scales to zero, and a cold start takes 44–53 s, so it would fire on every cold start. Latency is on the dashboard.

The dashboard, the uptime check and the alerts are kept as code in [`src/monitoring/`](../src/monitoring/). The monthly budget's email is set on the billing account ([`budget.sh`](../src/monitoring/budget.sh)). A model's ranking quality is checked when it is trained, by the pipeline's `register` step ([`src/pipeline/`](../src/pipeline/)).

## Reading logs

Read logs in the console (**Logging > Logs Explorer**) or with `gcloud logging read`:

```bash
# embed, last hour
gcloud logging read 'resource.type=cloud_run_revision AND resource.labels.service_name=embed' \
  --project rumi-ac215 --freshness 1h
# errors from any Cloud Run service, last day
gcloud logging read 'resource.type=cloud_run_revision AND severity>=ERROR' --project rumi-ac215 --freshness 1d
# the training pipeline, last day
gcloud logging read 'resource.type=ml_job' --project rumi-ac215 --freshness 1d
```

## No user text in the logs

What users type about their research is personal, so it never reaches a log:
- it is sent in request bodies, and request logs only keep URLs;
- our own log lines record counts and timings, not text.

Checked on `embed`: a query with a unique marker word was sent, and the marker appeared in no log.
