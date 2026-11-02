# Monitoring

Every service on GCP writes to **Cloud Logging** in project `rumi-ac215`, with no setup of ours. Read it in the console (**Logging > Logs Explorer**) or with `gcloud logging read` (needs `roles/logging.viewer`; teammates have Viewer).

## What is logged

| Service | Logs | Metrics (console page) |
|---|---|---|
| `embed` (Cloud Run) | One request log per call (method, path, status, latency, size); our line `embedded N texts (query) in X s`; startup line with the model, GPU and dtype; errors with stack traces | Cloud Run > `embed` > Metrics: requests, latency, instances, GPU use |
| `api` (Cloud Run) | Same request log; our `/search` line records timings and the query's length | Cloud Run > `api` > Metrics |
| Cloud SQL `rumi-db` | `postgres.log`: errors, checkpoints, vacuum | Cloud SQL > `rumi-db` > System insights: CPU, memory, connections |
| Training pipeline (Vertex AI) | Each step's stdout and stderr; the run's state per step | Vertex AI > Pipelines > the run's graph |
| Deploys (GitHub Actions) | Build and deploy steps of `deploy-embed.yml` | GitHub > Actions |

Errors from Cloud Run also appear grouped in **Error Reporting**.

## Reading logs

```bash
# embed, last hour
gcloud logging read 'resource.type=cloud_run_revision AND resource.labels.service_name=embed' \
  --project rumi-ac215 --freshness 1h --limit 50
# only errors, any Cloud Run service
gcloud logging read 'resource.type=cloud_run_revision AND severity>=ERROR' --project rumi-ac215 --freshness 1d
# Cloud SQL
gcloud logging read 'resource.type=cloudsql_database' --project rumi-ac215 --freshness 1h --limit 50
# a training pipeline's steps
gcloud logging read 'resource.type=ml_job' --project rumi-ac215 --freshness 1d --limit 50
```

## No user text in the logs

A research description is personal, so no log records it:
- Queries travel in **POST bodies** (`/search`, `/context-search`, `embed`'s `/embed`); request logs keep URLs, never bodies.
- Our own log lines record counts, lengths and timings only.
- Postgres logs SQL with `$1`-style parameters, and their values aren't printed on errors (`log_parameter_max_length_on_error` is 0).

**Checked 2026-11-02 on `embed`:** a query containing a random marker string was sent; none of the 3 log entries it produced contained the marker. Repeat the check for `api` once it is deployed.
