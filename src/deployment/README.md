# deployment: Rumi on Kubernetes

Runs the app (`frontend`, `api` and Postgres) on a local Kubernetes cluster made with [kind](https://kind.sigs.k8s.io/) ("Kubernetes in Docker"), with an autoscaler that adds API pods under load. The pipeline steps don't run in the cluster: the database starts with the example day that `make app` uses (the 112 papers of 2026-10-09, already embedded). The same app also runs on a GKE cluster at https://getrumi.me, beside Cloud Run: see [On GKE](#on-gke).

## What you need

- **Docker Desktop**, running.
- **kubectl**: Docker Desktop includes one (`kubectl version --client`).
- **kind v0.33.0**, one file. On a Mac with Apple silicon (for Linux or an Intel Mac, replace `darwin-arm64` with `linux-amd64` or `darwin-amd64`):

  ```bash
  curl -fLo kind-darwin-arm64 https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-darwin-arm64
  curl -fLo kind-darwin-arm64.sha256sum https://github.com/kubernetes-sigs/kind/releases/download/v0.33.0/kind-darwin-arm64.sha256sum
  shasum -a 256 -c kind-darwin-arm64.sha256sum   # stop if it doesn't say OK
  chmod +x kind-darwin-arm64 && mv kind-darwin-arm64 ~/.local/bin/kind   # any folder on your PATH
  ```

- **Optional, for live search:** `../secrets/embed-invoker.json`, the key that may call the embedding service on Cloud Run (main README, Setup). Without it, the app shows example papers (`SEARCH_MODE=mock`).

## Run

```bash
src/deployment/scripts/create-cluster.sh   # the cluster and metrics-server: 1 min 33 s here
src/deployment/scripts/deploy.sh           # build the images, load them into the cluster, start Rumi
# then open http://localhost:8080 in a browser; the API's routes are at http://localhost:9090/docs
src/deployment/scripts/delete-cluster.sh   # remove the cluster and its database
```

- **`deploy.sh`** runs `make setup` first (`.env`, `../secrets/postgres_password` and the example day, each made only if missing), so it also works on a fresh clone. It took 62 s here with the images' layers already in Docker's cache; the first time, Docker also downloads the base images and packages.
- **Run it again** after a code change: it rebuilds the images and replaces the pods one at a time.
- **`SEARCH_MODE=mock src/deployment/scripts/deploy.sh`** shows example papers even with the key.
- **The first front page can take ~45 s** while the GPU service on Cloud Run wakes up (48 s here); later ones took 35–45 ms. Each profile is embedded once, then its vector is stored in Postgres.

The front page served by the cluster, for the development user:

![Rumi's front page at localhost:8080, served by the kind cluster](screenshots/app.png)

Useful commands (the scripts set `kubectl` to this cluster and the `rumi` namespace):

```bash
kubectl get pods -o wide          # each pod and the node it runs on
kubectl get hpa,pods              # the autoscaler and every pod
kubectl get pods -w               # watch pods come and go (-w takes one resource type; Ctrl-C to stop)
kubectl logs -l app=api --prefix  # the API's logs, from every pod
kubectl exec -it db-0 -- psql -U rumi   # the database
```

## What runs in the cluster

| Object | File | What it is |
|---|---|---|
| Cluster | `kind.yaml` | One control-plane node and two workers, each a Docker container, on Kubernetes 1.36.4. Ports 8080 and 9090 on this laptop (only) reach the frontend and the API |
| Namespace `rumi` | `k8s/base/namespace.yaml` | Holds every object below |
| StatefulSet `db` + Service | `k8s/kind/db.yaml` | Postgres + pgvector, one copy with its own 2 GiB volume. Its image (`db/Dockerfile`) adds the example day, which Postgres loads the first time it starts |
| Deployment `api` + ConfigMap + Service | `k8s/base/api.yaml`, settings in `k8s/kind/settings.yaml` | The API on port 9000, 2 to 6 pods. On kind, the Service is also a NodePort (30090, `k8s/kind/node-ports.yaml`), for `load.sh` |
| HorizontalPodAutoscaler `api` | `k8s/base/hpa.yaml` | Keeps the API's CPU near 70% of its 200m request, between 2 and 6 pods |
| Deployment `frontend` + Service | `k8s/base/frontend.yaml` | The web app on port 3000, 2 pods. On kind, NodePort 30080 |
| Secret `rumi-secrets`, ConfigMap `api-mode` | made by `deploy.sh` | The database password and the embedding key, from `../secrets`; `SEARCH_MODE` |

**Two layers ([kustomize](https://kubectl.docs.kubernetes.io/references/kustomize/) overlays):** `k8s/base` holds what any Rumi cluster runs; `k8s/kind` adds what only this laptop's cluster has (its own Postgres, no sign-in, `localhost` addresses, node ports), and `k8s/gke` what only the cloud cluster has ([On GKE](#on-gke)). `kubectl kustomize src/deployment/k8s/kind` prints the result without applying it.

## Design choices

- **kind with two workers**, so the scheduler spreads pods across nodes (in the demo below, 3 API pods on each worker). The GKE cluster runs the same `k8s/base` with a registry and a load balancer instead of `kind load` and NodePorts ([On GKE](#on-gke)).
- **No image registry:** `deploy.sh` builds each image on the laptop and copies it into every node with `kind load docker-image`.
- **The database is a StatefulSet with one copy:** it is the only piece with data on a disk, and a disk that attaches to one node at a time (`ReadWriteOnce`). A Deployment's rolling update would start a second Postgres on the same files. The data survives a pod restart; `delete-cluster.sh` removes it.
- **The API's Deployment has no `replicas`:** the autoscaler sets it. Writing it there would reset a scaled-out API on every `kubectl apply`.
- **Three probes on the API:**
  - *startup*: up to a minute to start listening;
  - *readiness* on `/health`, which also checks the database, so a pod gets traffic only once it can answer;
  - *liveness* only checks that port 9000 listens, so a database blip doesn't restart every API pod.
- **Any API pod can answer any request:** profiles, votes and Gemini credit are in Postgres, and the per-user limits use Postgres locks. So is the claim that has each paper's Gemini texts written once, whichever pod asks first (`item_text_claims`). Checked: a profile saved through one pod gave the same front page from both.
- **Up to 6 API pods:** each opens at most 4 database connections, 24 in all, under Postgres's default of 100.
- **Scale down after 1 minute** of low CPU instead of Kubernetes's default 5, so the demo shows it.
- **Security:**
  - the API and frontend run as their image's non-root user (uid 1000), without privilege escalation or Linux capabilities;
  - no pod gets a token for the Kubernetes API;
  - the keys are a Secret made from `../secrets` by `deploy.sh`, never a file in the repository;
  - the Gemini key isn't given to the cluster, so it makes no Gemini calls and costs nothing.

## Autoscaling demo

In one terminal, watch the autoscaler and the pods, refreshed every 2 s (`kubectl get -w` takes only one resource type):

```bash
while true; do clear; date +%T; kubectl get hpa,pods; sleep 2; done   # Ctrl-C to stop
```

In another, send the load: front-page requests (`GET /digest`) for the development user, as if many people opened Rumi at once. Each ranks the day's papers against the profile in Postgres; none reaches the GPU service or Gemini.

```bash
src/deployment/scripts/load.sh 30000 16   # 30,000 requests, 16 at a time
```

Measured on 2026-11-29 (a Mac with Apple silicon; Docker Desktop with 10 CPUs and 8 GB), sampling the autoscaler every 5 s:

| | |
|---|---|
| Requests | 30,000 of 30,000 OK in 347 s; 95% within 0.28 s |
| First new pods | 36 s after the load started: 2 → 4 (CPU at 120% of the request) |
| Maximum | 6 pods after 52 s (CPU at 243%), each ready within 10 s; 3 on each worker |
| During the load | 6 pods, CPU at about 80% of the request |
| After the load | 6 → 3 pods 72 s after it stopped, 2 pods after 87 s |
| Restarts | none |
| A second run | the same: 30,000 of 30,000 OK in 347 s; 95% within 0.29 s |

- **Why 2 → 4 → 6:** the autoscaler asks for ⌈pods × CPU ÷ target⌉. 2 × 120% ÷ 70% gives 4; 4 × 243% ÷ 70% gives 14, capped at 6.
- **More pods didn't mean more throughput:** 86 requests/s on average with 6 pods, against 125/s in a 500-request run on 2 pods, while each pod used only about 160m of CPU. So the API wasn't the bottleneck at the end; the database or the load itself (one `curl` process per request on the same laptop) may be. Not measured further.

The watch loop in a later run: during the load, 6 API pods with the CPU at 82% of the request (4 of them under 2 minutes old), then after it, back to 2 pods at 1%:

![The autoscaler at 6 API pods during the load](screenshots/hpa-scale-up.png)

![The autoscaler back at 2 API pods after the load](screenshots/hpa-scale-down.png)

## Limits

- **Example day only:** the cluster runs no pipeline, so no new papers arrive.
- **Figures:** the example day has them since v2. A cluster made before keeps its old database (Postgres loads the example day only into an empty volume): run `delete-cluster.sh`, then create and deploy again.
- **The load goes straight to the API** (port 9090), not through the frontend, whose 2 pods don't scale.

## On GKE

The app on a Google Kubernetes Engine cluster in us-east4, at https://getrumi.me, beside the Cloud Run services (which stay as the fallback). It runs exactly what Cloud Run runs: `deploy-gke.sh` reads the images and the API's settings from the live Cloud Run services, so the two can't drift apart.

**Status: live since 2026-12-10.** Both Pulumi stacks are applied, the certificate is active, and https://getrumi.me serves the app from 2 API pods and 2 frontend pods over the 2 nodes. Sign-in, the three account connections and the front page work there. `deploy-gke.yml` has deployed to it from `main`.

| What | File | What it is |
|---|---|---|
| Address and certificate | `deploy_base/` (Pulumi) | A global static IP (`rumi-gateway-ip`), and a Google-managed certificate for `getrumi.me` in Certificate Manager (map `rumi-certmap`). A stack of its own, so the cluster can be destroyed while the DNS records stay right |
| Cluster | `deploy_k8s/` (Pulumi) | A Standard zonal cluster `rumi` in us-east4-a with 2 `e2-standard-2` nodes; nodes without public addresses, going out through Cloud NAT; Workload Identity, the Gateway API and the Secret Manager add-on |
| The app | `k8s/gke/` on top of `k8s/base` | The API's pods run as the Google service account `rumi-api` (`api.yaml`), reach Cloud SQL `rumi-db` through a Cloud SQL Auth Proxy beside each API container and mount their secrets from Secret Manager (`api-pod.yaml`); sign-in is on; a Gateway gives the frontend a Google load balancer with HTTPS, HTTP redirected to HTTPS (`gateway.yaml`). The API stays inside the cluster, as it is private on Cloud Run |
| Deploy | `scripts/deploy-gke.sh`, `.github/workflows/deploy-gke.yml` | Copies the images and the API's settings from Cloud Run, applies `k8s/gke`, waits for the pods and the load balancer, then loads `https://getrumi.me/`. The workflow runs it after each successful Deploy app on `main`, when the cluster's files change on `main`, or by hand |
| Take down | `scripts/destroy-gke.sh` | Deletes the app first, so GKE removes the load balancer, then the cluster |

**Cost** (list prices read on 2026-12-10): about **$4.63 a day**: the 2 nodes $3.62, their disks $0.22, the load balancer's forwarding rules $0.60, Cloud NAT $0.19. GKE's free tier covers one zonal cluster's $2.40-a-day fee, if no other cluster on the billing account uses it; the address is free while the load balancer uses it, and the certificate is free (the first 100 are). Traffic is extra (the load balancer $0.009 per GB, Cloud NAT $0.045 per GB).

### Set it up once

Needs `gcloud` (signed in, and `gcloud auth application-default login` for Pulumi), the [Pulumi CLI](https://www.pulumi.com/docs/iac/download-install/), `gcloud components install gke-gcloud-auth-plugin`, `uv`, `jq` and `kubectl`. Pulumi keeps its state in `gs://rumi-ac215-pulumi`. The stacks hold no secrets, so their passphrase is empty:

```bash
export PULUMI_CONFIG_PASSPHRASE=
cd src/deployment/deploy_base && pulumi stack select --create prod && pulumi up
pulumi stack output dns_records   # add both at getrumi.me's DNS: the A record and the certificate's CNAME
cd ../deploy_k8s && pulumi stack select --create prod && pulumi up
```

Then, once, by a project admin: let the API's Kubernetes account act as `rumi-api` (it calls `embed` on Cloud Run, which needs the account itself), and read the 4 secrets `k8s/gke/api.yaml` lists:

```bash
gcloud iam service-accounts add-iam-policy-binding rumi-api@rumi-ac215.iam.gserviceaccount.com \
  --role roles/iam.workloadIdentityUser --member "serviceAccount:rumi-ac215.svc.id.goog[rumi/api]"
for secret in rumi-db-password rumi-github-oauth rumi-notion-oauth rumi-slack-oauth; do
  gcloud secrets add-iam-policy-binding $secret --project rumi-ac215 --role roles/secretmanager.secretAccessor \
    --member principal://iam.googleapis.com/projects/924630456969/locations/global/workloadIdentityPools/rumi-ac215.svc.id.goog/subject/ns/rumi/sa/api
done
```

The new address also needs Firebase's authorized domains, the web key's referrers, and the GitHub, Notion and Slack apps' callback addresses (`https://getrumi.me/connect/<provider>/callback`).

### Deploy

```bash
src/deployment/scripts/deploy-gke.sh           # by hand; the workflow runs the same after each deploy
src/deployment/scripts/deploy-gke.sh --print   # the manifests it would apply; changes nothing
```

### Scale by hand

The autoscaler would undo a manual scale, so remove it for the demo; the next deploy puts it back:

```bash
kubectl -n rumi delete hpa api
kubectl -n rumi scale deployment/api --replicas=6
kubectl -n rumi get pods -o wide        # 6 API pods, spread over the 2 nodes
kubectl -n rumi scale deployment/api --replicas=2
src/deployment/scripts/deploy-gke.sh    # the autoscaler again (k8s/base/hpa.yaml)
```

Run on the cluster on 2026-12-10 ([the whole log](logs/gke-scale-2026-12-10.log), each command with its time and output):

| | |
|---|---|
| Before | 2 API pods, one on each node; the autoscaler at 1% of its 70% target |
| `scale --replicas=6` | 6 of 6 ready 14 s later, 3 on each node, no restarts |
| With 6 pods | `https://getrumi.me/welcome` answered 200 in 0.15 s |
| `scale --replicas=2` | back to the 2 first pods within 45 s |
| After | `deploy-gke.sh` put the autoscaler back (2 to 6 pods) |

```
$ kubectl -n rumi scale deployment/api --replicas=6
deployment.apps/api scaled
$ kubectl -n rumi get deployment api
NAME   READY   UP-TO-DATE   AVAILABLE   AGE
api    6/6     6            6           52m
$ kubectl -n rumi scale deployment/api --replicas=2
deployment.apps/api scaled
$ kubectl -n rumi get deployment api
NAME   READY   UP-TO-DATE   AVAILABLE   AGE
api    2/2     2            2           53m
```

### Take it down

```bash
src/deployment/scripts/destroy-gke.sh                                # the app, then the cluster
cd src/deployment/deploy_base && pulumi destroy --stack prod         # then the address and certificate
```

### Checked on the cluster, and not yet

- **Checked (12/10):** the API's pods reach Cloud SQL through the proxy and mount their 4 secrets (`/health` answers 200, and the front page loads for a signed-in user), with `automountServiceAccountToken: false`. 6 API pods fit on the 2 nodes beside GKE's own pods.
- **Not yet:** a call to `embed` or to Gemini from a pod (a new profile, a chat answer).
- The proxy's small requests (50m CPU, 64 MiB), against Google's example of 1 CPU and 2 GiB for a busy proxy.
- Connections: Cloud SQL's `db-g1-small` allows 50; 6 API pods here (24) plus one during a rolling update (4), the Cloud Run API (4, 8 during its deploys) and the daily run's jobs share them.
