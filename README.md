# Rumi

Rumi keeps academics up to date with new research. Every morning it loads the day's papers, picks the ones that fit your own work, explains why, and on Mondays and Fridays emails the best of them.

Alexandre Bismuth, Jackson Isidor, Rachel Wang, Iris Wu. AC215, Harvard, fall 2026.

**Live app:** https://getrumi.me (Kubernetes) and https://frontend-924630456969.us-east4.run.app (Cloud Run, the fallback). Both run the same images on the same database.

![Rumi's front page](docs/wireframes/app/front-page-1280.png)

## Milestone 5

| Requirement | Where it is | State |
|---|---|---|
| The app on a Kubernetes cluster | [`src/deployment/`](src/deployment/README.md#on-gke): a GKE cluster, HTTPS on `getrumi.me` | Live since 12/10 |
| Scaling up and down, with commands and logs | [Scale by hand](src/deployment/README.md#scale-by-hand) on GKE, with [its log](src/deployment/logs/gke-scale-2026-12-10.log); [autoscaling under load](src/deployment/README.md#autoscaling-demo) on a local cluster, with screenshots | Done 12/10: 2 → 6 → 2 API pods |
| Unit tests in every container, on every pull request | [`ci.yml`](.github/workflows/ci.yml), [`docs/testing.md`](docs/testing.md) | Done |
| Integration tests of the API on every pull request | [`ci.yml`](.github/workflows/ci.yml): the API's routes on a real Postgres, then the running app in a browser | Done |
| Deploy to the cluster on a merge to `main` | [`deploy-gke.yml`](.github/workflows/deploy-gke.yml) | Done; first run 12/10 |
| At least 70% line coverage, and what is untested | [`docs/testing.md`](docs/testing.md#coverage): every service is at 83% or more | Done |
| Preprocessing, training and evaluation in one pipeline | [`src/pipeline/`](src/pipeline/README.md) on Vertex AI | Done |
| Retraining started by new data or code | [`ml-pipeline.yml`](.github/workflows/ml-pipeline.yml) | Done; the first automatic run (12/10) is still waiting for a GPU |
| Only models past a threshold are deployed | [The model gate](#the-model-gate) | The gate decides; serving its choice is not automatic yet ([Known issues](#known-issues-and-limitations)) |

**New since Milestone 4:**
- **A new edition every morning.** At 8:03 am Eastern, Google Cloud downloads, converts and indexes the day's arXiv papers with no one involved ([`src/daily_run/`](src/daily_run/README.md)). 557 papers took 63 minutes on 12/09.
- **A front page over the last 4 editions,** ordered by how well each paper fits you and how much attention it gets.
- **Comments on the paper page,** from Hacker News, with a summary of how people reacted.
- **The email, sent:** Mondays and Fridays, with the best papers since the last one.
- **The cluster,** beside Cloud Run, deployed by the same pipeline.
- **Retraining by itself,** and a gate that judges each new model on researchers who played no part in choosing it.

The earlier milestones' deliverables, the pipeline's details and the retrieval examples: [`docs/milestones-2-4.md`](docs/milestones-2-4.md).

## How it works

```mermaid
flowchart LR
    arxiv[(arXiv)] --> run[daily run<br/>download, convert, index]
    run --> db[(Postgres<br/>+ pgvector)]
    run -.-> embed[embed<br/>GPU, Cloud Run]
    db --> api[api<br/>FastAPI]
    api -.-> embed
    api -.-> gemini[Gemini<br/>Vertex AI]
    api --> frontend[frontend<br/>Next.js]
    frontend --> you((you))
```

- **The daily run** fetches each paper, cuts it into passages and turns each passage into a vector with our embedding model.
- **Your profile** (your papers, repositories, notes and topics) becomes a vector too. The front page is the papers whose passages are closest to it, reordered by your 👍/👎.
- **Gemini** writes each paper's headline and summary the first time someone sees it, and answers questions in the paper's chat.
- **Training** fine-tunes the embedding model on researchers' ratings; a gate decides whether a new model is better.

The full design, with data flow and API contract: [`docs/design/`](docs/design/README.md). Each service has its own README in `src/<service>/`.

## Prerequisites and setup

You need Docker Desktop (Compose 2.20 or later), git and make, and about 25 GB of free disk.

```bash
git clone https://github.com/alexandre-bismuth/AC215_Rumi.git
cd AC215_Rumi
make app
```

Then open http://localhost:3000. Nothing else is needed:
- **The first `make app`** creates `.env` and a database password, and loads an example day of 112 papers. It takes about 8 minutes; later starts take about 10 seconds.
- **No cloud key is required.** Without one, searches are embedded on your CPU and the Gemini features are off. The two optional keys go in `../secrets/`, outside the repository ([details](docs/milestones-2-4.md#setup)).
- **Sign-in is off locally:** everyone is a built-in development user.

To work on the cloud side you also need `gcloud`, `kubectl`, `uv` and the [Pulumi CLI](https://www.pulumi.com/docs/iac/download-install/), and access to the project `rumi-ac215`.

## Deployment instructions

Everything deploys from `main`. A merge runs the tests, then only the deploys whose files changed.

| What | How it deploys | Details |
|---|---|---|
| The app on Cloud Run (`api`, `frontend`) | [`deploy-app.yml`](.github/workflows/deploy-app.yml), on a merge | [`src/api/`](src/api/README.md#deployment-cloud-run) |
| The app on the GKE cluster | [`deploy-gke.yml`](.github/workflows/deploy-gke.yml), after each Cloud Run deploy | [`src/deployment/`](src/deployment/README.md#on-gke) |
| The embedding service (`embed`, one GPU) | [`deploy-embed.yml`](.github/workflows/deploy-embed.yml), on a merge | [`src/embed/`](src/embed/README.md) |
| The daily run's jobs, workflow and schedule | [`daily-run.yml`](.github/workflows/daily-run.yml), on a merge | [`src/daily_run/`](src/daily_run/README.md) |
| A training run | [`ml-pipeline.yml`](.github/workflows/ml-pipeline.yml), on a merge that changes training code or data | [`src/pipeline/`](src/pipeline/README.md#automatic-runs) |

Each can also be started by hand: Actions, the workflow's name, then Run workflow.

**The cluster, from nothing.** Two Pulumi programs create it, then one script deploys the app ([full steps](src/deployment/README.md#set-it-up-once)):

```bash
export PULUMI_CONFIG_PASSPHRASE=
cd src/deployment/deploy_base && pulumi stack select --create prod && pulumi up   # the address and the HTTPS certificate
cd ../deploy_k8s && pulumi stack select --create prod && pulumi up                # the network and the cluster: 2 nodes
cd ../../.. && src/deployment/scripts/deploy-gke.sh
```

**Scale it by hand:**

```bash
kubectl -n rumi delete hpa api                       # the autoscaler would undo a manual scale
kubectl -n rumi scale deployment/api --replicas=6
kubectl -n rumi get pods -o wide                     # 6 API pods over the 2 nodes
kubectl -n rumi scale deployment/api --replicas=2
src/deployment/scripts/deploy-gke.sh                 # puts the autoscaler back
```

On 12/10 the 6 pods were ready 14 seconds after the command, 3 on each node, and the site kept answering ([log](src/deployment/logs/gke-scale-2026-12-10.log)).

Left alone, the autoscaler keeps 2 to 6 API pods. On a local cluster, 30,000 front-page requests took it from 2 to 6 pods in 52 seconds and back to 2 within 87 seconds of the load ending ([measurements and screenshots](src/deployment/README.md#autoscaling-demo)).

**Take the cluster down:** `src/deployment/scripts/destroy-gke.sh`. It costs about $4.63 a day while it runs.

### The model gate

A new model replaces the current one only if both hold ([`register.py`](src/pipeline/register.py)):

1. Its NDCG@5 gain over the base model is above 0 for the whole 95% interval.
2. It beats the current champion's NDCG@5 on the same data.

Both are measured on `val2`, a set of researchers that took no part in training or in choosing the settings. A rejected model is recorded and changes nothing. The last full run was rejected this way: its gain on test was +0.006, with an interval reaching below 0, so the base model is still the one served.

## Usage details and examples

**Use the app.** Open https://getrumi.me and sign in with Google or GitHub. Describe your research or connect GitHub, Notion or Slack, pick topics, and the front page shows the papers that fit. Vote 👍/👎 to reorder it, open a paper to read its summary and comments, and ask its chat a question.

**Run it locally:** `make app`, then http://localhost:3000. Every API route is listed at http://localhost:9000/docs.

**Call the deployed API.** It is private: call it with a Google account that has the Invoker role.

```bash
API=https://api-924630456969.us-east4.run.app
TOKEN=$(gcloud auth print-identity-token)
curl -s -H "Authorization: Bearer $TOKEN" $API/health
curl -s -X POST $API/search -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"q": "I study accent classification and whether it generalizes across corpora.", "limit": 3}'
```

`/search` returns the 3 passages closest to that description, each with its paper and score ([more requests](src/api/README.md#example-requests)).

**Run the pipeline on your laptop:** set `ARXIV_CONTACT_EMAIL` in `.env`, then `make run`. It downloads, converts and indexes one day of papers, then starts the app on them.

**Train a model:**

```bash
cd src/pipeline && uv run python pipeline.py --run --snapshot 20261106-200   # 200 researchers: about 30 minutes of GPU
```

**Test:**

```bash
make test          # unit and integration tests of every service, with the 70% gate
make test-system   # the running app over HTTP (make app in another terminal)
make lint
```

## Known issues and limitations

- **A promoted model is not served automatically.** The gate chooses the champion, but switching the site to it is still a manual step. No retrained model has passed the gate so far, so the base model is served.
- **Training waits for a GPU.** Runs queue for a free one for up to a day; two test runs waited the full day and got none.
- **The first front page after the morning's load can fail.** The database reads the new edition from disk the first time, which can exceed the API's 10-second limit. Loading the page again works.
- **The first search after a quiet spell is slow.** The embedding service scales to zero and takes about 45 seconds to start its GPU.
- **A refusal from arXiv can delay an edition.** arXiv's API refused the 8:03 am start on 12/10 and 12/11. The run waits up to 8 minutes, and a second start at 12:03 pm Eastern resumes a failed morning. GitHub's schedule can run that start hours late, and then it starts nothing (before noon, or while an edition runs). If arXiv still refuses then, the edition is started by hand.
- **Only arXiv and Hacker News are in the daily run.** The labs' announcements and Bluesky comments are built but not scheduled.
- **The front page's cutoff is a fixed score** (0.55), set on a few test profiles and not yet calibrated on real votes.
- **More API pods did not serve more requests** in the load test (6 pods against 2), so the limit is elsewhere: the database or the test itself. Not measured further.
- **The database allows 50 connections,** shared by the cluster's pods, Cloud Run and the daily run.
- **Gemini features are by invite,** each approved reader with a $10 credit.
- **Some papers lose pages:** a PDF that takes over 5 minutes to convert is dropped, 1 or 2 papers an edition.

## Repository layout

```
.github/workflows/     CI and the five deploys
docker-compose.yml     every service on a laptop
Makefile               make app, run, test, test-system, lint
src/
  ingest_papers/       arXiv → the day's papers
  process_papers/      papers → passages and figures
  index/               passages → vectors in Postgres
  ingest_hn/, ingest_bluesky/, load_posts/     comments on our papers
  ingest_announcements/                        the labs' announcements
  daily_run/           the morning's run in Google Cloud
  embed/               the embedding model as a GPU service
  api/                 the backend (FastAPI)
  frontend/            the web app (Next.js)
  prepare_data/, train/, pipeline/             training data, training, the Vertex AI pipeline
  deployment/          Kubernetes: local (kind) and GKE, with Pulumi
  monitoring/          dashboard and alerts, applied from code
  loadtest/            load test and cost per user
  common/              code shared by the steps
tests/system/          the running app, called over HTTP
docs/                  design, testing, monitoring, earlier milestones
```
