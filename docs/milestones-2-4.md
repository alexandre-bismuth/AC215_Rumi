# Rumi: Milestones 2 to 4

The README as it was before Milestone 5, kept for the earlier milestones' deliverables, the pipeline's details and the retrieval examples. The current one is [`README.md`](../README.md).

Rumi keeps academics up to date with new research. Every day it picks the papers that matter in your field and the ones that fit your own work, explains why, and on Mondays and Fridays emails the best of them.

Alexandre Bismuth, Jackson Isidor, Rachel Wang, Iris Wu.

## Milestone 4

**Live app:** https://frontend-924630456969.us-east4.run.app

![Rumi's front page, served by the API from the example day](wireframes/app/front-page-1280.png)

| Deliverable | Where |
|---|---|
| Application design: wireframes, user flows, architecture, data flow, sequences, API contract, code organization | [`docs/design/`](design/README.md) |
| Tests, how to run them, and coverage | [`docs/testing.md`](testing.md) |
| CI on every pull request and push to `main` | [`ci.yml`](../.github/workflows/ci.yml) |
| Load test: p95 latency and cost per user per day | [`src/loadtest/`](../src/loadtest/README.md) |

**What's new:**
- **Onboarding with sources:** connect GitHub, Notion or Slack, find a Semantic Scholar profile, or add a PDF, links, notes or a few words. Then pick topics.
- **Front page:** the day's papers that fit your work, each with a headline, a one-line summary and why it is there.
- **Paper chat:** ask about any paper; the answer streams in, about the paper or about your own research.
- **Account pages:** change sources, topics and email preferences, or delete everything.
- **Gemini invites:** Gemini features are invite-only; an admin approves requests on `/admin`.
- **Votes in the ranking:** past 👍/👎 reorder the front page, as tested offline on held-out researchers (NDCG@5 0.857 → 0.891).
- **More papers, with figures:** ingest fetches five arXiv categories, about 327 papers a day (the live site keeps the 112 papers of 10/09 until the daily run), and each paper shows its first figure from arXiv.
- **Hacker News discussions:** a new pipeline step, [`src/ingest_hn/`](../src/ingest_hn/), reads each day's Hacker News stories and links them to our papers by URL, arXiv id or title. On the 112 papers of 10/09, 3 were discussed, and all 7 links were right; the paper page shows them once the API serves the links.
- **Load test:** [Locust](../src/loadtest/) plays one researcher's day (searches, the front page, papers, votes) against the local app. With `embed` on the CPU of one 4-vCPU machine, 20 users got p95 of 3.7 s for `/search` (CPU embedding; 0.2–0.7 s on the GPU) and 160 ms or less for every other route, with no errors. Counting only the GPU seconds each search uses, the cost is at least $0.003 per user per day at 100 users. `embed`'s GPU is billed while its instance is up, up to 10 minutes after its last request (about $1.05 an hour), so that time sets the real figure: at most $0.25 per user if one instance stays up all day.
- **Kubernetes:** the app on a local kind cluster, with an autoscaler from 2 to 6 API pods ([`src/deployment/`](../src/deployment/)).
- **Training:** one full run of the four-step pipeline from `main`. Version 3 is registered, not promoted: its NDCG@5 gain on test could be 0 (+0.006, interval from −0.005), so the base model stays.

**Run it locally:** `make app` ([Setup](#setup)), then open http://localhost:3000. The API runs on http://localhost:9000, with every route at http://localhost:9000/docs.

**Testing:** pytest for unit, integration and system tests, Playwright for the browser, Ruff and ESLint for lint. CI runs them all; every service stays above 70% coverage (the API at 94%). How to run them by hand: [`docs/testing.md`](testing.md).

### Next steps for Milestone 5

- **A daily cloud run:** ingest, process and index each day's papers in the cloud, so the front page is new every morning.
- **More sources of context:** richer profiles from the user's own tools.
- **Discussions on the paper page:** the API serves the Hacker News links, and the daily run fetches them.
- **Kubernetes in the cloud:** the kind manifests on a cloud cluster.
- **Automatic retraining:** retrain when enough new votes arrive, deployed only past the model gate.
- **A real "Must see"** and **the weekly email, sent**.
- **Beta users:** their votes set the front page's cutoff ([#61](https://github.com/alexandre-bismuth/AC215_Rumi/issues/61)).

## Milestone 3

**Live app:** https://frontend-924630456969.us-east4.run.app

| Deliverable | Where |
|---|---|
| Fine-tuned embedding model, tracked in W&B | [`src/train/`](../src/train/), with the [W&B screenshots](../src/train/README.md#results) |
| Training pipeline on Vertex AI: prepare data → train → evaluate → register | [`src/pipeline/`](../src/pipeline/) |
| App deployed on Cloud Run, redeployed on every push to `main` | [`src/api/`](../src/api/README.md#deployment-cloud-run), [`deploy-app.yml`](../.github/workflows/deploy-app.yml) |
| Monitoring: logs, a dashboard and emailed alerts | [`docs/monitoring.md`](monitoring.md), [`src/monitoring/`](../src/monitoring/) |
| Documented, tested API | [`src/api/`](../src/api/), with [a call to the deployed API](#call-the-deployed-api) |

**What changed since Milestone 2:**
- **Training:** Qwen3-Embedding-0.6B fine-tuned on Scholar Inbox ratings ([`src/prepare_data/`](../src/prepare_data/)). The best setting gained +0.015 NDCG@5 on validation, but only +0.005 [−0.007, +0.017] on test, so the base model stays served. The Model Registry keeps every run.
- **Search:** `/search` is now vector only, with the instruction the model was trained with (+0.014 NDCG@5 over the hybrid search).
- **Cloud:** the database is on Cloud SQL, and the api and frontend run on Cloud Run beside `embed`.
- **Retrieval comparison:** on held-out researchers, one embedding search ranks as well as Gemini reading every abstract, or Gemini searching them with grep, for a tiny fraction of the cost ([`compare_retrieval.py`](../src/api/compare_retrieval.py)).

### Reproduce

```bash
cd src/pipeline && uv run python pipeline.py --run   # train, evaluate and register a model
```

Deploy: push to `main`, or Actions > Deploy app > Run workflow.

### Call the deployed API

The API is private: call it with a Google account that has the Invoker role. Every route is in [`src/api/`](../src/api/README.md#example-requests).

```bash
API=https://api-924630456969.us-east4.run.app
curl -s -H "Authorization: Bearer $(gcloud auth print-identity-token)" $API/health
curl -s -X POST $API/search -H "Authorization: Bearer $(gcloud auth print-identity-token)" \
  -H 'Content-Type: application/json' \
  -d '{"q": "I study accent classification and whether it generalizes across corpora.", "limit": 3}'
```

![curl calls to the deployed API: /health, then /search's three best passages for a profile](api-call/curl-deployed-api.png)

### Next steps for Milestone 4

- **A production-grade frontend:** real sign-in with Firebase ([#16](https://github.com/alexandre-bismuth/AC215_Rumi/issues/16)), and a more polished, complete app.
- **Profiles that last:** profiles and feedback live in the API's memory today, so every redeploy wipes them. They move to Cloud SQL.
- **The weekly email:** send it, and render its math: the preview still shows raw LaTeX.
- **The digest's cutoff:** "Relevant to you" hides papers that score under 0.60, a first setting from 8 test profiles. We will tune it on real 👍/👎 ([#61](https://github.com/alexandre-bismuth/AC215_Rumi/issues/61)).
- **Better reasons:** an LLM judge writes why each paper fits, instead of quoting its closest passage.
- **A daily cloud run:** ingest, process and index each day's papers in the cloud, and fill "Must see" with real papers.

## Milestone 2

| Deliverable | Where |
|---|---|
| App wireframes | [`docs/wireframes/ms2/`](wireframes/ms2/), in the [design document](design/README.md#1-wireframes-and-user-flows) |
| One container per step, each with a Dockerfile and a uv `pyproject.toml` | `src/<service>/` |
| One-command pipeline | `make run` ([`docker-compose.yml`](../docker-compose.yml)) |
| Pipeline documentation and exact run instructions | [Pipeline](#pipeline), [Setup](#setup), [Run](#run) |
| Data versioning | Run manifests, see [Data and versions](#data-and-versions) |
| Retrieval example: query → retrieved context, with logs | [Retrieval example](#retrieval-example) |
| Beyond the requirements: retrieval by an LLM that reads the papers, loaded like skills | [In-context retrieval, like skills](#in-context-retrieval-like-skills) |
| Pipeline logs and a sample input → output | [`docs/pipeline-run/`](pipeline-run/): the logs and manifests of a whole-day run, and one paper traced from arXiv to search results |
| Screenshot of the running containers | [`docs/pipeline-run/`](pipeline-run/#screenshots) |
| App skeleton: UI talking to the API | `make run`, then http://localhost:3000 ([`src/frontend/`](../src/frontend/), [`src/api/`](../src/api/)) |

## How it works

```mermaid
flowchart LR
    arxiv[(arXiv)] --> ingest[ingest_papers<br/>download new papers]
    ingest --> process[process_papers<br/>text, chunks, figures]
    process --> index[index<br/>embed chunks]
    index --> db[(Postgres<br/>+ pgvector)]
    index -.-> embed[embed<br/>GPU, Cloud Run]
    db --> api[api<br/>FastAPI :9000]
    api -.-> embed
    api -.-> gemini[Gemini<br/>Vertex AI]
    api --> frontend[frontend<br/>Next.js :3000]
```

- **Pipeline:** each step runs in its own container, once per day of papers, and passes data to the next only through files in `data/`.
- **Search:** chunks are embedded with Qwen3-Embedding-0.6B on a cloud GPU (`embed`) and stored in Postgres with pgvector. `/search` returns the chunks closest to the user's profile ([Retrieval example](#retrieval-example)). `/context-search` lets an LLM (Gemini) choose and read the papers instead ([In-context retrieval](#in-context-retrieval-like-skills)).
- **App:** the frontend shows the day's papers as a digest, ranked by the API against what the user wrote about their research. With `SEARCH_MODE=live` (`.env.example`), "Relevant to you" comes from `/search` over the latest indexed day; with `SEARCH_MODE=mock`, it shows example papers. Profiles and 👍/👎 are kept in Postgres in both modes.
- **Placeholders in Milestone 2:** summaries and reasons (the start of the abstract, the passage that matched) until an LLM writes them, and "Must see" (example papers) until Milestone 4.

## Pipeline

`make run` runs the steps below in order for the day set by `RUMI_DAY` in `.env`; each starts only if the one before succeeded.

| Order | Container | What it does | Reads | Writes |
|---|---|---|---|---|
| | `db` | Postgres 17 with pgvector: stores the papers and their embedded chunks. Keeps running | | Docker volume `pgdata` |
| 1 | [`ingest_papers`](../src/ingest_papers/) | Lists the day's NLP and machine learning papers on arXiv (cs.CL, cs.LG, cs.AI, cs.IR, stat.ML), then downloads each paper's HTML, or its PDF if it has no HTML | arXiv (`export.arxiv.org`) | `raw/arxiv/<day>/`, `normalized/items/arxiv/<day>.jsonl` |
| 2 | [`process_papers`](../src/process_papers/) | Converts each paper with Docling, cuts it into chunks of at most 512 tokens, and lists its figures. Works offline | Step 1's files | `derived/chunks/arxiv/<day>.jsonl`, `derived/figures/arxiv/<day>.jsonl` |
| 3 | [`index`](../src/index/) | Embeds each chunk with Qwen3-Embedding-0.6B on a cloud GPU (an NVIDIA L4 on Cloud Run), then loads the papers, chunks and figures into `db` | The items (step 1), chunks and figures (step 2) | Tables `items`, `chunks` and `figures` in `db` |

Each container's README, linked above, gives its settings, design choices and known limits.

| Step | 2 papers (`RUMI_MAX_PAPERS=2`) | Time for a whole cs.CL day (112 papers) | Whole day, five categories (442 papers on 2026-11-16) |
|---|---|---|---|
| `ingest_papers` | 1 min, mostly waiting for arXiv's API: 2 papers, both as HTML | 2 min 36 s | 12 min 25 s |
| `process_papers` | 6 s: 267 chunks, 7 figures | 5 min 22 s: 9,749 chunks (4.2 min of it on the 7 papers that only have a PDF) | 24 min 51 s: 45,282 chunks (19.5 min of it on the 23 papers that only have a PDF) |
| `index` | 7 s (from an Apple M1 laptop) | 3 min 33 s, of which 190 s embedding 2.67M tokens | 17 min 4 s, of which 905 s embedding 12.7M tokens |

`index` takes ~45 s more when the GPU service has scaled to zero. Logs, manifests and screenshots: [`docs/pipeline-run/`](pipeline-run/). The screenshots are from the first whole-day run (2026-10-19, 10,197 chunks); we then dropped junk chunks and re-ran, and the examples below use that rerun.

## Repository layout

```
docker-compose.yml     every service; `make run` starts them all
Makefile               make app, make run, make setup, make test, make test-system, make lint
.env.example           settings, copied to .env on the first make app or make run
src/
  common/              shared code: schemas, data paths, run manifests (a package, not a container)
  ingest_papers/       arXiv → raw downloads + normalized items
  ingest_hn/           Hacker News stories → links to the papers they discuss
  load_posts/          posts about papers, from every source → Postgres
  process_papers/      raw papers → chunks + figures
  index/               chunks → embeddings in Postgres + pgvector
  embed/               the embedding model as a GPU service on Cloud Run (used by index and /search), or on the CPU in make app without the GPU key
  api/                 FastAPI backend: the app's routes, /search and /context-search
  frontend/            Next.js web app
  pipeline/            Vertex AI training pipeline: prepare data → train → evaluate → register
  train/               fine-tunes the embedding model on researchers' 👍/👎 and evaluates it (the pipeline's train and evaluate steps)
  monitoring/          Cloud Monitoring dashboard and alerts, applied from code
  deployment/          the app on a local Kubernetes cluster (kind)
  loadtest/            Locust load test: p95 latency and cost per user per day
tests/
  system/              system tests: the running app, called over HTTP (make test-system)
templates/
  python-service/      starting point for a new Python service
docs/
  design/              the application design document
  pipeline-run/        logs, manifests and screenshots of a whole-day run
  monitoring.md        logs, the dashboard and the alerts: what they show and how to read them
  testing.md           the tests, how to run them, what CI runs, and coverage
  wireframes/          the MS2 wireframes (ms2/) and screenshots of the app today (app/)
data/                  pipeline data (created on the first run, never committed)
```

## Setup

You need Docker Desktop (with Compose 2.20 or later), git and make, and about 25 GB of free disk space for the images and Docker's build cache: without the GPU key (below), the CPU `embed` image and its build cache take most of it, and `embed` needs ~3 GB of Docker's memory.

```bash
git clone https://github.com/alexandre-bismuth/AC215_Rumi.git
cd AC215_Rumi
make app
```

Nothing else is needed. The first `make app` (or `make run`) creates what is missing: `.env`, copied from `.env.example`, and a random password for the local database in `../secrets/postgres_password`, outside the repo. Before `make run`, set `ARXIV_CONTACT_EMAIL` in `.env`.

**Cloud keys.** Two Google service-account keys (ask the team for them) go in `../secrets/`, outside the repo, which `db`, `index` and `api` mount read-only at `/secrets`. Each account can do one thing only:

| Key | Allows | Used by | Without it |
|---|---|---|---|
| `embed-invoker.json` | Calling our GPU embedding service | `index`, and the API's `/search` | `make app` embeds search queries on this machine's CPU, in an `embed` container, and says so in a large banner: a much longer first start, and slightly slower searches ([Run](#run)). For `index`, add `EMBED_URL=` to `.env`: it embeds on this machine's CPU (same model, ~2 hours for a whole day), and `/search` then works in `make app` only |
| `llm-service-account.json` | Using Vertex AI (Gemini) | The API's `/context-search` | `/context-search` answers 503; everything else works |

**Sign-in.** On a laptop, sign-in is off and everyone is a built-in development user, unless `../secrets/firebase_api_key` holds Firebase's web key (ask the team). The live app requires signing in with Google or GitHub.

Run outside Docker, `index` uses your own Google login instead, after `gcloud auth application-default login` once. The Gemini model is set in `.env` (`LLM_MODEL`, `LLM_LOCATION`, `LLM_THINKING`).

## Run

**The app**, without the pipeline:

```bash
make app
```

Then open http://localhost:3000 and describe your research: "Relevant to you" ranks the day's papers against it. The API's routes are listed at http://localhost:9000/docs. Ctrl-C stops the app.

On a new database, `make app` loads an example day: the 112 cs.CL papers of 2026-10-09, with their chunks, the vectors `index` computed on the GPU, and their 641 figures (the images load from arXiv). It downloads it once (29 MB, from our public bucket, checked against its SHA-256); a database that already exists is left as it is, even empty (to start again from the example day: `docker compose --profile cpu down -v`, which deletes the database, then `make app`). Papers whose licence doesn't allow us to redistribute their text (48 of 112) keep their title, abstract, authors, vectors and figures, but a sentence replaces the text of their passages, and their figures have no caption. [`src/index/example_day.sh`](../src/index/example_day.sh) builds the file.

Without the GPU key, on an Apple M4 Pro, the first `make app` took 8 minutes, almost all of it building the `embed` image (3 GB of PyTorch and CUDA libraries, then the 1.2 GB model). Later runs start in ~10 s, and a search takes 0.3–1 s.

**The pipeline**, then the app:

```bash
make run
```

This builds the images, starts `db`, and runs the three steps in order. Once `index` has exited, the pipeline is done; `db`, `api` and `frontend` keep running until you press Ctrl-C, and the app shows the day `make run` indexed.

Use `make run` and `make app` rather than `docker compose up`: they also record the git commit the images were built from.

**Check the results**, in a second terminal while `db` runs (or after `docker compose up -d db`):

```bash
ls data/manifests/*/                                     # one manifest per step run
docker compose exec db psql -U rumi -c "SELECT count(*) FROM items" -c "SELECT count(*) FROM chunks"
```

**Run again:** `make run` re-runs every step. Files already downloaded are not fetched again, and `index` replaces the day's rows in `db`.

**Run one step on its own**, with the images built by the last `make run`:

```bash
docker compose run --rm --no-deps process_papers                    # --no-deps: skip the steps before it
docker compose up -d db && docker compose run --rm --no-deps index   # index also needs db
```

Then run the steps after it too, so their outputs come from the new files.

**Stop:**

```bash
docker compose --profile cpu down      # remove the containers; data/ and the database are kept
docker compose --profile cpu down -v   # also delete the Docker volumes, including the database (make app then loads the example day again)
```

`--profile cpu` also removes `embed`, which `make app` runs without the GPU key.

While `db` runs, Postgres is reachable from this laptop at `localhost:5432` (user and database `rumi`, password in `../secrets/postgres_password`).

## Retrieval example

Once `index` has loaded a day, the API's `/search` finds the passages closest to a user's research profile: it embeds the profile on the GPU service, then Postgres returns the chunks nearest to it by cosine distance.

**Milestone 3 change:** `/search` is now vector only. In Milestone 2 it also ran a keyword search and fused the two with reciprocal rank fusion; on 556 held-out users that ranked their papers worse (NDCG@5 0.856 vs 0.869). The example below is from Milestone 2, with the hybrid search: its keyword-only results (6, 8 and 10) are gone now. Details: [`src/api/README.md`](../src/api/README.md#how-search-works-searchpy-retrieval).

**Example:** a question worded differently from the paper it should find (*Vision Transformers Learn Word Meaning from Images Alone*), with `db` running and the day indexed:

```bash
docker compose run --rm --no-deps api python search.py "models that figure out what words mean just by looking at pictures"
```

Retrieved context (the first 10 chunks, best first):

| Rank | Score | Found by | Paper | Section |
|---|---|---|---|---|
| 1 | 0.0304 | keyword + vector | Vision Transformers Learn Word Meaning from Images Alone | Abstract |
| 2 | 0.0260 | keyword + vector | same | 4 Lexical Structure > Spelling. |
| 3 | 0.0223 | keyword + vector | same | 1 Introduction |
| 4 | 0.0211 | keyword + vector | same | 2 Related Work > The geometry of word meaning |
| 5 | 0.0164 | vector | same | (none: the title and authors) |
| 6 | 0.0164 | keyword | Towards Enriching Design-Time Models with Evidence from Simulation and Operational Activities | 2 BACKGROUNDAND PROBLEM STATEMENT |
| 7 | 0.0161 | vector | Vision Transformers Learn Word Meaning from Images Alone | 1 Introduction |
| 8 | 0.0161 | keyword | Learnable Low-Rank Polynomial Sketch for Effective Linear Attention | 4 Experiments > 4.1 Zero-Shot NLP Benchmarks |
| 9 | 0.0159 | vector | Vision Transformers Learn Word Meaning from Images Alone | 4 Lexical Structure > Spelling. |
| 10 | 0.0156 | keyword | Neurograf v1: An End-to-End Romanian-First Language Model Family | 5. Base-Model Capability and Knowledge Scaling |

- The right paper fills the first five places (rank 1 is its abstract: "Can a vision model learn what words mean from pixels alone?").
- The unrelated papers at 6, 8 and 10 were found by keyword search alone, on common words such as "models". On its own, keyword search ranks two of them above the right paper; fusion keeps them below every chunk both searches agree on.
- The log line below shows 0.33 s to embed the question (the GPU service was awake) and 0.08 s to search. It records the question's length, not its text, since questions can hold a user's own words. The API takes the question in the request body, not the URL, because URLs are written to access logs.

<details>
<summary>Full output, with the log line</summary>

```text
query: models that figure out what words mean just by looking at pictures

2026-10-20 00:41:35,817 search: query of 66 characters: embedded in 0.33 s, searched in 0.081 s, 10 results: ['arxiv:2610.13252#c0001', 'arxiv:2610.13252#c0038', 'arxiv:2610.13252#c0004', 'arxiv:2610.13252#c0010', 'arxiv:2610.13252#c0000', 'arxiv:2610.13456#c0006', 'arxiv:2610.13252#c0002', 'arxiv:2610.14219#c0037', 'arxiv:2610.13252#c0041', 'arxiv:2610.13134#c0076']
1. 0.0304 (keyword + vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   Abstract
   Can a vision model learn what words mean from pixels alone? We show that the two largest DINOv3 vision transformers organize words rendered in images by word meaning, despite being pretrained using self-supervision on images only, without paired captions, class labels, or other language supervision....

2. 0.0260 (keyword + vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   4 Lexical Structure > Spelling.
   Table 2: Word directions in DINOv3-H and DINOv3-7B align with the classes they name. Matched cosine similarity is the mean cosine similarity of the 200 word directions with the visual directions of the classes they name. Word-to-class ranks the 1,000 visual directions for a word direction; class-to-...

3. 0.0223 (keyword + vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   1 Introduction
   We analyze rendered words using word directions: embedding differences between word images and matched controls, averaged across backgrounds and centered over the vocabulary. Controlling for spelling similarity and rendering conditions, we find: (1) In DINOv3-H and DINOv3-7B, country-capital pairs a...

4. 0.0211 (keyword + vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   2 Related Work > The geometry of word meaning.
   Words used in similar contexts tend to have related meanings (
Harris, 1954
) ; distributional semantic models leverage contextual co-occurrence to learn a representation of word meanings. In such models, word embeddings encode semantic relations as similar vector offsets, for example between countr...

5. 0.0164 (vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   
   Anders Gjølbye
† †
thanks: Equal contribution. Sebastian Ray Mason
† †
footnotemark: Stella Frank Lars Kai Hansen Computer Science Affiliation: Technical University of Denmark Email:
[agjma@dtu.dk](mailto:)
Note: Code is available at
[gjoelbye/vision-word-semantics](https://github.com/gjoelbye/visio...

6. 0.0164 (keyword) arxiv:2610.13456: Towards Enriching Design-Time Models with Evidence from Simulation and Operational Activities
   2 BACKGROUNDAND PROBLEM STATEMENT
   The knowledge acquired from the simulation, experimentation, and operation activities then needs to be incorporated into persistent design-time models. In this work, we consider a particular form of model evolution denoted as model enrichment. We refer to model enrichment as the evolution in which e...

7. 0.0161 (vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   1 Introduction
   Can knowledge of semantic relations among words emerge in models trained on images alone? Self-supervised vision models learn representations organized by the semantic categories of depicted objects (
Oquab et al., 2024
;
Siméoni et al., 2026
) . Written words can also appear within their training i...

8. 0.0161 (keyword) arxiv:2610.14219: Learnable Low-Rank Polynomial Sketch for Effective Linear Attention
   4 Experiments > 4.1 Zero-Shot NLP Benchmarks
   | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models | 360M Models |
|---------------|---------------|---------------|---------------|---------------|---------------|---------------|---------------|---------------...

9. 0.0159 (vector) arxiv:2610.13252: Vision Transformers Learn Word Meaning from Images Alone
   4 Lexical Structure > Spelling.
   | | | | | | |
|-----------------|---------------------------|-----------------|---------------|-----------------|---------------|
| CLIP-B | 0.237 $\pm$.010 | 0.855 $\pm$.025 | 1 | 0.845 $\pm$.026 | 1 |
| SigLIP2-B | 0.184 $\pm$.009 | 0.630 $\pm$.034 | 2 | 0.735 $\pm$.031 | 2 |
| Untrained ViT-B | 0...

10. 0.0156 (keyword) arxiv:2610.13134: Neurograf v1: An End-to-End Romanian-First Language Model Family
   5. Base-Model Capability and Knowledge Scaling
   The 160M model reaches approximately 34-38% accuracy relatively early and subsequently fluctuates within a narrow range, ending at 35.9%. The 560M model similarly rises rapidly into the low-40% range and ends at 42.2%. In contrast, the billion-parameter models sustain substantially higher performanc...
```

</details>

**Through the API**, as the app calls it, while `make run` (or `docker compose up api`) is running:

```bash
curl http://localhost:9000/search -H 'Content-Type: application/json' \
  -d '{"q": "models that figure out what words mean just by looking at pictures", "limit": 3}'
```

It returns the same chunks as JSON (paper id, title, url, authors, date, section, text, score, which searches found it), and the `api` container logs the same line.

## In-context retrieval, like skills

`/search` decides what is relevant by similarity. The API has a second approach, `/context-search`, where an LLM decides instead: Gemini 3.8 Flash on Vertex AI reads the day's papers the way an AI agent loads skills, in three levels, and goes deeper only into the papers it judges relevant.

| Level | For a skill | For a paper here | How the model gets it |
|---|---|---|---|
| 1. Always in context | Its name and description | Its title and abstract: all 112 papers of the day, 35k tokens | In the prompt from the first turn |
| 2. When it looks relevant | Its `SKILL.md` | Its outline: every heading, numbered, with its size | `open_paper(paper_id)` |
| 3. When needed | The files bundled with it | One section's text, subsections included, each chunk marked with its id | `read_section(paper_id, section)` |

The model calls these tools in a loop until it calls `submit_results` with the relevant papers, best first, each with a reason and the chunks it relied on, possibly none. The API keeps a cited chunk only if the model was shown it during the request.

**Caps** bound one request's cost: 12 turns, 16 papers opened, 32 sections read, 32,000 characters per section.

Details: [`src/api/README.md`](../src/api/README.md#how-context-search-works-context_searchpy).

**Example:** a research description with several relevant papers that day, with `db` running, the day indexed and the Gemini key in place ([Setup](#setup)):

```bash
docker compose run --rm --no-deps api python context_search.py "I work on making LLM inference cheaper for long contexts: KV-cache memory, prefix caching, and sparse or linear attention."
```

In 8 turns, the model opened the outlines of 9 papers (level 2). It read 10 sections of the 5 (level 3: abstracts, introductions, background, related work), about 9,200 tokens of the day's ~2.2M, then submitted them:

| Rank | Paper | The model's reason (shortened) | Passages cited |
|---|---|---|---|
| 1 | Adaptive DHiSparse: Speculative Decoding over a Load-Adaptive KV Hierarchy | KV-cache memory exhaustion in long-context serving, met with speculative decoding over a load-adaptive hierarchical sparse KV cache | 6, 1. Introduction and 2.1 |
| 2 | KV-Repurpose: A Testbed for Evaluating Non-Prefix KV-Cache Reuse | Extends vLLM's prefix caching to reuse KV caches beyond exact prefixes, raising cache hit rates and cutting time to first token | 3, 1 Introduction |
| 3 | Learnable Low-Rank Polynomial Sketch for Effective Linear Attention | Linear attention: linear instead of quadratic cost in sequence length, with little approximation error | 5, Abstract and 2 Preliminaries |
| 4 | Taking Tokenization off the Host for Agentic LLM Serving | With prefix caching, tokenization becomes the time-to-first-token bottleneck; a GPU tokenizer speeds it up | 4, Abstract and 1 Introduction |
| 5 | S³R: Fast and Faithful RL Rollouts via Self-Sparse Speculative Decoding | Sparse-attention drafting with exact verification, cutting KV-cache traffic in long-context generation | 3, Abstract and 2 Related Work |

The request's length, the turns and tools used, the tokens and the time is logged: 365,364 input tokens (292,263 from Gemini's cache), 1,384 output tokens, 22.1 s.

<details>
<summary>Full output, with the log line</summary>

```text
request: I work on making LLM inference cheaper for long contexts: KV-cache memory, prefix caching, and sparse or linear attention.

2026-10-20 00:42:45,277 context_search: request of 122 characters: gemini-3.8-flash, 8 turns, 9 papers opened, 10 sections read, 365364 input tokens (292263 cached), 1384 output + 0 thinking tokens, 22.1 s, 5 results: ['arxiv:2610.13708', 'arxiv:2610.13060', 'arxiv:2610.14219', 'arxiv:2610.13325', 'arxiv:2610.13202']

what the model did:
  turn 1: open_paper(paper_id=arxiv:2610.13060) -> outline of 27 sections
  turn 1: open_paper(paper_id=arxiv:2610.13708) -> outline of 59 sections
  turn 1: open_paper(paper_id=arxiv:2610.14219) -> outline of 36 sections
  turn 1: open_paper(paper_id=arxiv:2610.13202) -> outline of 100 sections
  turn 1: open_paper(paper_id=arxiv:2610.13325) -> outline of 23 sections
  turn 2: open_paper(paper_id=arxiv:2610.12864) -> outline of 38 sections
  turn 2: open_paper(paper_id=arxiv:2610.12939) -> outline of 24 sections
  turn 2: read_section(paper_id=arxiv:2610.13060, section=2) -> section 2 (1 Introduction): 3 chunks, ~892 tokens
  turn 2: read_section(paper_id=arxiv:2610.13708, section=1) -> section 1 (1. Introduction): 4 chunks, ~1,638 tokens
  turn 3: read_section(paper_id=arxiv:2610.14219, section=1) -> section 1 (Abstract): 1 chunks, ~342 tokens
  turn 3: read_section(paper_id=arxiv:2610.13325, section=1) -> section 1 (Abstract): 2 chunks, ~401 tokens
  turn 4: open_paper(paper_id=arxiv:2610.13041) -> outline of 50 sections
  turn 4: open_paper(paper_id=arxiv:2610.13035) -> outline of 69 sections
  turn 5: read_section(paper_id=arxiv:2610.13202, section=1) -> section 1 (Abstract): 1 chunks, ~426 tokens
  turn 5: read_section(paper_id=arxiv:2610.13325, section=2) -> section 2 (1 Introduction): 8 chunks, ~2,897 tokens
  turn 6: read_section(paper_id=arxiv:2610.14219, section=3) -> section 3 (2 Preliminaries): 8 chunks, ~1,699 tokens
  turn 6: read_section(paper_id=arxiv:2610.13708, section=3) -> section 3 (2.1. Sparse Attention and KV Residency): 2 chunks, ~496 tokens
  turn 7: read_section(paper_id=arxiv:2610.13202, section=4) -> section 4 (2.1 Efficient Reinforcement Learning for LLMs): 1 chunks, ~186 tokens
  turn 7: read_section(paper_id=arxiv:2610.13202, section=5) -> section 5 (2.2 Sparse and Other Approximate RL Rollouts): 1 chunks, ~253 tokens
  turn 8: submit_results() -> 5 papers

results (gemini-3.8-flash):
1. arxiv:2610.13708: Adaptive DHiSparse: Speculative Decoding over a Load-Adaptive KV Hierarchy
   why: Introduces Adaptive DHiSparse, which addresses KV-cache memory exhaustion in long-context serving by combining speculative decoding with a load-adaptive hierarchical sparse KV cache.
   - [arxiv:2610.13708#c0000] 1. Introduction
   - [arxiv:2610.13708#c0001] 1. Introduction
   - [arxiv:2610.13708#c0002] 1. Introduction
   - [arxiv:2610.13708#c0003] 1. Introduction
   - [arxiv:2610.13708#c0004] 2. Background > 2.1. Sparse Attention and KV Residency
   - [arxiv:2610.13708#c0005] 2. Background > 2.1. Sparse Attention and KV Residency
2. arxiv:2610.13060: KV-Repurpose: A Testbed for Evaluating Non-Prefix KV-Cache Reuse
   why: Presents KV-Repurpose, a system and testbed extending prefix caching in vLLM to support non-prefix segment-wise KV-cache reuse for long-context RAG workloads, significantly raising cache hit rates and cutting TTFT.
   - [arxiv:2610.13060#c0002] 1 Introduction
   - [arxiv:2610.13060#c0003] 1 Introduction
   - [arxiv:2610.13060#c0004] 1 Introduction
3. arxiv:2610.14219: Learnable Low-Rank Polynomial Sketch for Effective Linear Attention
   why: Proposes Learnable Low-Rank Polynomial Sketch (LLoPS) for linear attention, reducing softmax attention's quadratic complexity in sequence length to linear complexity with minimal approximation error.
   - [arxiv:2610.14219#c0001] Abstract
   - [arxiv:2610.14219#c0005] 2 Preliminaries > 2.1 Softmax-based Full Attention
   - [arxiv:2610.14219#c0006] 2 Preliminaries > 2.2 Linear Attention
   - [arxiv:2610.14219#c0007] 2 Preliminaries > 2.2 Linear Attention
   - [arxiv:2610.14219#c0012] 2 Preliminaries > 2.3 Related Work > Polynomial Sketches for Neural Networks.
4. arxiv:2610.13325: Taking Tokenization off the Host for Agentic LLM Serving
   why: Addresses long-context prefix-cached serving where tokenization becomes the main bottleneck to TTFT, providing a CUDA-graph GPU tokenizer that greatly accelerates prefix-cached request throughput in vLLM and Dynamo.
   - [arxiv:2610.13325#c0000] Abstract
   - [arxiv:2610.13325#c0002] 1 Introduction
   - [arxiv:2610.13325#c0003] 1 Introduction
   - [arxiv:2610.13325#c0006] 1 Introduction
5. arxiv:2610.13202: S$^3$R: Fast and Faithful RL Rollouts via Self-Sparse Speculative Decoding
   why: Proposes S^3R (Self-Sparse Speculative Rollouts), which uses sparse attention drafting and exact verification to cut KV-cache traffic and attention overhead during long-context autoregressive generation.
   - [arxiv:2610.13202#c0001] Abstract
   - [arxiv:2610.13202#c0007] 2 Related Work > 2.1 Efficient Reinforcement Learning for LLMs
   - [arxiv:2610.13202#c0008] 2 Related Work > 2.2 Sparse and Other Approximate RL Rollouts
```

</details>

**Compared with `/search`**, on 5 illustrative requests that we chose and judged ourselves (no relevance labels yet). For `/search`, papers are ranked by their best chunk among the top 50, as the app's digest does:

| Request | `/search` | `/context-search` | Turns, time, cost |
|---|---|---|---|
| "models that figure out what words mean just by looking at pictures" (the [Retrieval example](#retrieval-example)) | Right paper first, then 4 unrelated (keyword matches) | Only the right paper, after reading its introduction | 3, 6 s, $0.04 |
| A research description: what visual training alone teaches a model about words | Right paper first, then 4 weak matches | Only the right paper, after reading its introduction | 3, 6 s, $0.04 |
| Long-context inference (above) | The same 5, in another order | The same 5, as in 5 earlier runs | 8, 22 s, $0.08 |
| "I study protein structure prediction with diffusion models for drug discovery." | A diffusion paper with a protein experiment first, then 4 without protein work | Only that paper, after reading its "4.4 Protein sequence and structure" | 3, 6 s, $0.04 |
| "I study coral reef ecology and how ocean acidification affects reef fish." (no such paper that day) | 5 papers anyway (it always returns the closest) | None, as in 5 earlier runs | 1, 15 s, $0.04 |

- **On these requests, the two agree on what is relevant:** the same first paper on the 4 requests that have one, the same five on the broad request.
- **The LLM adds judgment:** it returns only what is relevant, possibly nothing, and gives a reason with the passages behind it.
- **It costs time and money:** 6–22 s and $0.04–0.08 per request here (3–63 s and $0.02–0.11 over all 32 test requests), against ~0.4 s and no LLM call for `/search` (plus ~45 s when the GPU service has scaled to zero).
- **Which ranks better** is measured in Milestone 3, on held-out users with relevance labels, along with cost and latency.

**Cost.** Each turn resends the whole conversation, starting with the 35k tokens of titles and abstracts, so input tokens dominate. The requests above sent 35k–365k input tokens and cost $0.04–0.08 at Gemini 3.8 Flash's prices ($0.75 per million input tokens, a tenth of that when cached, $3.75 output). A request hitting all ceilings consumes $2.30–3.60.

**Through the API**, while the app is running:

```bash
curl -X POST http://localhost:9000/context-search -H 'Content-Type: application/json' \
  -d '{"q": "I work on making LLM inference cheaper for long contexts", "limit": 5}'
```

The API returns the papers with their reasons and cited passages, the trace of tool calls, the token counts and the time.

**Limits:** the model sees only the latest indexed day, and 276 of the day's 9,749 chunks can't be read (they sit past the 32,000-character cap in 8 long sections with no subheadings, mostly appendix tables).

## Data and versions

All pipeline data lives in `data/`, mounted at `/data` in every container. A run processes every paper submitted on `RUMI_DAY` in `ingest_papers`' categories (about 330 a day; the run documented here was cs.CL only, 112 papers on 2026-10-09), so re-running a day rewrites the same files. That day is a calendar day in UTC; the daily run sets `RUMI_DAY_KIND=edition` instead, for what arrived between two daily runs (`src/common/rumi_common/days.py`).

| Layer | Path | Contents |
|---|---|---|
| raw | `raw/<source>/<day>/` | Downloads exactly as received (API responses, HTML, PDF) |
| normalized | `normalized/items/<source>/<day>.jsonl` | One `Item` per line (title, abstract, authors, …) |
| derived | `derived/chunks/<source>/<day>.jsonl`, `derived/figures/<source>/<day>.jsonl` | Chunks to embed; figures (caption, and the image's arXiv address or a file path). One file per source, like the items |
| manifests | `manifests/<step>/<run_id>.json` | One per step run |

Chunks and figures used to be one file per day (`derived/chunks/<day>.jsonl`). To index such a day again, move its two files under `arxiv/` first ([`index`'s README](../src/index/README.md#inputs-and-outputs)).

The database tables (`items`, `chunks`) live in the Docker volume `pgdata`.

**Which data version each container used** is recorded in a manifest that every successful step run writes, and never overwrites.

<details>
<summary>Example: the manifest of <code>process_papers</code> in the 2-paper run (checksums shortened)</summary>

```json
{
  "run_id": "process_papers-20261018T001057Z",
  "step": "process_papers",
  "started_at": "2026-10-18T00:10:57.260649+00:00",
  "finished_at": "2026-10-18T00:10:59.692492+00:00",
  "code_version": "4677a5b",
  "params": {
    "day": "2026-10-09",
    "tokenizer": "Qwen/Qwen3-Embedding-0.6B@97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
    "max_tokens": 512,
    "path_allowance": 48,
    "drop_sections": ["references", "bibliography"],
    "docling": "2.140.0"
  },
  "inputs": [
    {"path": "normalized/items/arxiv/2026-10-09.jsonl", "sha256": "7445be2a…", "records": 2},
    {"path": "raw/arxiv/2026-10-09", "sha256": "cdc8e100…"}
  ],
  "outputs": [
    {"path": "derived/chunks/arxiv/2026-10-09.jsonl", "sha256": "afbb2ee6…", "records": 267},
    {"path": "derived/figures/arxiv/2026-10-09.jsonl", "sha256": "15cce95e…", "records": 7}
  ]
}
```

</details>

- `code_version` is the git commit the image was built from.
- Each file is identified by its checksum. A step's input checksums are the output checksums of the run that wrote those files, so the manifests chain back to the raw downloads.
- What each container reads, and the versions it records in `params`:

  | Container | Reads | `params` |
  |---|---|---|
  | `ingest_papers` | arXiv: the day's listing, then each paper at the version listed (`<id>v<n>`), so a re-run gets the same files even if the authors post a new version. It has no input file: the checksum of the raw folder it writes pins down what it downloaded | Day, categories, `max_papers` |
  | `process_papers` | The items file and raw folder written by `ingest_papers` | Tokenizer (model and revision), chunking settings, Docling version |
  | `index` | The items, chunks and figures files of each source | Embedding model, revision, dimensions, items per source, the sources that failed, and, when it embedded any chunk, the dtype and the GPU service it used (URL, GPU, code version). Its outputs are row counts, not files |

- Every record, and every database row, carries the `run_id` of the run that wrote it, so any output leads to its manifest:

  ```bash
  ls -t data/manifests/index/ | head -1                                         # the latest index run
  docker compose exec db psql -U rumi -c "SELECT DISTINCT run_id FROM chunks"   # the run that loaded the rows
  ```

- The three manifests of a whole-day run, and how their checksums link the steps: [`docs/pipeline-run/`](pipeline-run/#which-data-each-step-used).
- Fixed training and evaluation datasets (Milestone 3) will be versioned with DVC.

## Development

**Add a Python service:**

```bash
cp -R templates/python-service src/<name>
# replace my_step / my-step with <name> in its Dockerfile, pyproject.toml, main.py and README.md
cd src/<name> && uv lock
```

Then add it to `docker-compose.yml` (copy the `index` block), to the table in [Pipeline](#pipeline), and to `make test`.

**Every service** uses Python 3.12 with uv, runs as a non-root user, imports only `rumi_common` and its own code, takes its data paths from `rumi_common.paths`, writes a manifest per run, and reads secrets only from `/secrets`.

**Checks:** `make test` runs the tests (add a line for each new service) and fails if a service's tests cover under 70% of its code; `make lint` checks style with ruff. On every pull request and push to `main`, CI runs both, lints and builds the frontend, and runs the system tests against the app started with Docker Compose ([`docs/testing.md`](testing.md#ci)).
