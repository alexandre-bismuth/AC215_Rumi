# Monitoring

Every Rumi service on GCP writes its logs to **Cloud Logging**. Read them in the console (**Logging > Logs Explorer**) or with `gcloud logging read`.

## What is logged

| Service | What you see |
|---|---|
| `embed` (Cloud Run) | One line per request (status, latency) and how many texts it embedded; errors |
| `api` (Cloud Run) | One line per request; `/search` timings |
| Cloud SQL `rumi-db` | Database errors and maintenance |
| Training pipeline (Vertex AI) | Each step's output, and the run's progress in **Vertex AI > Pipelines** |

Request counts, latency and GPU use are on each Cloud Run service's **Metrics** tab.

## Reading logs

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
