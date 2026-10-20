# Rumi

Rumi keeps academics up to date with new research. Every day it picks the papers that matter in your field and the ones that fit your own work, explains why, and once a week emails the best of them.

AC215 (MLOps), Harvard, Fall 2026: Alexandre Bismuth, Jackson Isidor, Rachel Wang, Iris Wu.

## Milestone 2

| Deliverable | Where |
|---|---|
| App wireframes | [`docs/wireframes/`](docs/wireframes/) |
| One container per step, each with a Dockerfile and a uv `pyproject.toml` | `src/<service>/` |
| One-command pipeline | `make run` ([`docker-compose.yml`](docker-compose.yml)) |
| Pipeline documentation and exact run instructions | [Pipeline](#pipeline), [Setup](#setup), [Run](#run) |
| Data versioning | Run manifests, see [Data and versions](#data-and-versions) |
| Retrieval example: query → retrieved context, with logs | [Retrieval example](#retrieval-example) |
| Beyond the requirements: retrieval by an LLM that reads the papers, loaded like skills | [In-context retrieval, like skills](#in-context-retrieval-like-skills) |
| Pipeline logs and a sample input → output | [`docs/pipeline-run/`](docs/pipeline-run/): the logs and manifests of a whole-day run, and one paper traced from arXiv to search results |
| Screenshot of the running containers | [`docs/pipeline-run/`](docs/pipeline-run/#screenshots) |
| App skeleton: UI talking to the API | `make run`, then http://localhost:3000 ([`src/frontend/`](src/frontend/), [`src/api/`](src/api/)) |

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

- **Pipeline:** each step runs in its own container, once per day of papers. Steps pass data only through files in `data/`, so each can be run, tested and replaced on its own.
- **Search:** chunks are embedded with Qwen3-Embedding-0.6B on a cloud GPU (`embed`) and stored in Postgres with pgvector. The API's `/search` embeds the query the same way, then combines semantic and keyword search in one query ([Retrieval example](#retrieval-example)). `/context-search` lets an LLM (Gemini) choose and read the papers instead, like an agent loading skills ([In-context retrieval](#in-context-retrieval-like-skills)).
- **App:** the API ranks the day's papers against what the user wrote about their research; the frontend shows them as a daily digest. By default (`SEARCH_MODE=mock`) the app shows example papers, so it runs without the database or keys; with `SEARCH_MODE=live` the digest's "Relevant to you" comes from `/search` over the indexed day. In Milestone 2 the summaries and reasons are placeholders (the start of the abstract, the passage that matched) until an LLM writes them, and "Must see" is example papers until Milestone 4.

## Pipeline

`make run` starts the containers below. Each step runs once and exits, and the next step starts only if it succeeded. Steps share data only through files in `data/` (mounted at `/data` in every container), and each one processes the day of papers set by `RUMI_DAY` in `.env`.

| Order | Container | What it does | Reads | Writes |
|---|---|---|---|---|
| | `db` | Postgres 17 with pgvector: stores the papers and their embedded chunks. Keeps running | | Docker volume `pgdata` |
| 1 | [`ingest_papers`](src/ingest_papers/) | Lists the day's cs.CL papers on arXiv, then downloads each paper's HTML, or its PDF if it has no HTML | arXiv (`export.arxiv.org`) | `raw/arxiv/<day>/`, `normalized/items/arxiv/<day>.jsonl` |
| 2 | [`process_papers`](src/process_papers/) | Converts each paper with Docling, cuts it into chunks of at most 512 tokens, and lists its figures. Works offline | Step 1's files | `derived/chunks/<day>.jsonl`, `derived/figures/<day>.jsonl` |
| 3 | [`index`](src/index/) | Embeds each chunk with Qwen3-Embedding-0.6B on a cloud GPU (an NVIDIA L4 on Cloud Run), then loads the papers and chunks into `db` | The items (step 1) and chunks (step 2) | Tables `items` and `chunks` in `db` |

Each step also writes a manifest of what it read and wrote (see [Data and versions](#data-and-versions)). Each container's README, linked above, details its inputs and outputs, settings, design choices and known limits.

**Time.** A first timing test on an Apple M4 Pro laptop (Docker with 14 CPUs and 8 GB of memory) with the 2 newest papers of 2026-10-09 (`RUMI_MAX_PAPERS=2`). The `index` row was measured later, once the GPU service was ready, from an Apple M1 laptop:

| Stage | Time | Result |
|---|---|---|
| Building the images (first run only) | 7 min | Images for the three steps, plus Postgres's |
| `ingest_papers` | 1 min, mostly waiting for arXiv's API | 2 papers, both as HTML |
| `process_papers` | 6 s | 267 chunks, 7 figures |
| `index` | 7 s, plus ~45 s to wake the GPU service if it has scaled to zero | 2 papers and 267 embedded chunks in Postgres |

A whole day (112 papers) took 17 minutes on the same laptop on 2026-10-19: 2 min 36 s to download, 6 min to process (4.6 minutes of it on the 7 papers that only have a PDF), and 8 min 40 s for `index`, which spent 47 s waking the GPU service, 7 min 38 s embedding the 2.8M tokens of 10,197 chunks, and 14 s loading Postgres. After a review on 2026-10-20 we dropped junk chunks (code listings copied in base64, exact repeats, near-empty pieces) and re-ran `process_papers` (5 min 22 s) and `index` (3 min 33 s, of which 190 s embedding 2.67M tokens at 14,069 tokens/s): the day now has **9,749 chunks**, and every example below uses them. The logs and manifests of both runs, and screenshots of the first, are in [`docs/pipeline-run/`](docs/pipeline-run/). Times vary between runs: the download took 8 minutes in an earlier run, and the GPU service embedded the same chunks in 3.5 minutes on 2026-10-18. On a smaller laptop (Apple M1, Docker with 8 CPUs and 3.8 GB of memory), processing took 15 minutes, 11 of them on the 7 PDF-only papers.

## Repository layout

```
docker-compose.yml     every service; `make run` starts them all
Makefile               make run, make test, make lint
.env.example           pipeline settings, copied to .env
src/
  common/              shared code: schemas, data paths, run manifests (a package, not a container)
  ingest_papers/       arXiv → raw downloads + normalized items
  process_papers/      raw papers → chunks + figures
  index/               chunks → embeddings in Postgres + pgvector
  embed/               the embedding model as a GPU service on Cloud Run (used by index and /search)
  api/                 FastAPI backend: the app's routes, /search and /context-search
  frontend/            Next.js web app
templates/
  python-service/      starting point for a new Python service
docs/
  wireframes/          app screens
  pipeline-run/        logs, manifests and screenshots of a whole-day run
data/                  pipeline data (created on the first run, never committed)
```

## Setup

You need Docker Desktop (with Compose v2), git and make, and about 10 GB of free disk space for the images and Docker's build cache. We run it with 8 GB of memory for Docker. [uv](https://docs.astral.sh/uv/) is only needed to run tests or code outside Docker.

```bash
git clone https://github.com/alexandre-bismuth/AC215-RUMI.git
cd AC215-RUMI
mkdir -p ../secrets                                    # secrets, kept outside the repo
openssl rand -hex 16 > ../secrets/postgres_password   # the local database's password
cp .env.example .env                                   # then set ARXIV_CONTACT_EMAIL
```

The database reads `postgres_password` only when it is first created, so run the `openssl` line once. To change the password later, delete the database with `docker compose down -v`, then run again.

`index` embeds the chunks on our GPU service, which accepts only authorized Google accounts. In Docker, it uses the key of a service account allowed only to call that service: put it at `../secrets/embed-invoker.json` (ask the team for it). Run outside Docker, it uses your own Google login instead, after `gcloud auth application-default login` once. Without either, add `EMBED_URL=` to `.env` to embed on this machine's CPU: the same model, but about 2 hours for a whole day on a laptop. The API embeds search queries on the same GPU service, so without the key `/search` and the live digest answer 503: keep `SEARCH_MODE=mock`.

`/context-search` calls Gemini on Vertex AI with a second service account, allowed only to use Vertex AI: put its key at `../secrets/llm-service-account.json` (ask the team for it). Without it, everything else works and `/context-search` answers 503. The model is set in `.env` (`LLM_MODEL`, `LLM_LOCATION`, `LLM_THINKING`, copied from `.env.example`).

## Run

```bash
make run
```

This builds the images (7 minutes the first time, then only what changed), starts `db`, and runs the three steps in order. Each container's log lines start with its name. A step ends with `wrote /data/manifests/<step>/<run_id>.json`, then `<step>-1 exited with code 0`. Once `index` has exited, the pipeline is done; `db`, `api` and `frontend` keep running until you press Ctrl-C.

**Open the app** at http://localhost:3000: its footer says "API connected" when the web app reaches the API. It shows example papers unless `.env` has `SEARCH_MODE=live`, which ranks the indexed day against your description (it needs a day indexed and the embed key). The API's routes are listed at http://localhost:9000/docs. To start only the app, without the pipeline: `make app` (it records the git commit, like `make run`).

For a quick test, set `RUMI_MAX_PAPERS=2` in `.env` first (times in [Pipeline](#pipeline)).

Use `make run` rather than `docker compose up`: it also records the git commit the images were built from (otherwise manifests say `"unknown"`). Commit before a run you want to keep: uncommitted changes are recorded as `<commit>-dirty`.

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
docker compose down      # remove the containers; data/ and the database are kept
docker compose down -v   # also delete the Docker volumes, including the database
```

While `db` runs, Postgres is reachable from this laptop at `localhost:5432` (user and database `rumi`, password in `../secrets/postgres_password`).

## Retrieval example

Once `index` has loaded a day, the API's `/search` finds the passages that best match a question. It embeds the question on the GPU service, runs two searches over the chunks in Postgres, and merges them:

1. **Vector search:** the 50 chunks whose embeddings are closest to the question's (cosine distance). It finds passages that say the same thing in other words.
2. **Keyword search:** the 50 best chunks among those that contain any of the question's words, after stemming (Postgres full-text search), ranked by how many of the words appear and how close together (`ts_rank_cd`, which weighs rare and common words the same). It finds exact names and terms that embeddings can miss.
3. **Reciprocal rank fusion:** each chunk scores 1 / (60 + its rank) in each list it appears in, and the two scores add up, so chunks found by both searches come first.

How it works and why: [`src/api/README.md`](src/api/README.md#how-search-works-searchpy-retrieval).

**Example.** A question about one of the 112 papers of 2026-10-09 worded differently from the paper it should find (*Vision Transformers Learn Word Meaning from Images Alone*), run in the API's container with `db` up and the day indexed:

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
- The unrelated papers at 6, 8 and 10 were found by keyword search alone, on common words such as "models". Run on its own, keyword search ranks two of them above the right paper. Fusion keeps them below every chunk both searches agree on.
- The log line gives the time of each part: 0.33 s to embed the question on the GPU service, which was awake (~45 s more after it has scaled to zero), and 0.08 s for the search. It records the question's length, not its text, since questions can hold a user's own words. uvicorn's access log still shows the URL of each `GET /search`, question included; `/search` will take the question in the request body before the API is deployed (Milestone 3), as `/context-search` already does.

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
curl 'http://localhost:9000/search?q=models+that+figure+out+what+words+mean+just+by+looking+at+pictures&limit=3'
```

It returns the same chunks as JSON (paper id, title, url, authors, date, section, text, score, which searches found it), and the `api` container logs the same line.

## In-context retrieval, like skills

`/search` decides what is relevant by similarity. The API has a second approach, `/context-search`, where an LLM decides instead: Gemini 3.8 Flash on Vertex AI reads the day's papers the way an AI agent loads skills, in three levels, and goes deeper only into the papers it judges relevant.

| Level | For a skill | For a paper here | How the model gets it |
|---|---|---|---|
| 1. Always in context | Its name and description | Its title and abstract: all 112 papers of the day, 35k tokens | In the prompt from the first turn |
| 2. When it looks relevant | Its `SKILL.md` | Its outline: every heading, numbered, with its size | `open_paper(paper_id)` |
| 3. When needed | The files bundled with it | One section's text, subsections included, each chunk marked with its id | `read_section(paper_id, section)` |

The model calls these tools in a loop (Gemini function calling, like the course's agent example) until it calls `submit_results`: the relevant papers, best first, each with a reason and the ids of the chunks it relied on, or an empty list if none is relevant. The API then checks the answer: unknown paper ids are dropped, and a cited chunk is kept only if the model was shown it during this request. The block with each paper's title and authors is never shown.

**Caps** bound one request's cost: 12 turns (calls to the model), 16 papers opened, 32 sections read, and 32,000 characters per section read (~8k tokens of prose, ~13.6k of tables). They sit above what the model uses on its own: allowed 20 turns, 40 papers and 80 sections, 12 test requests (narrow, broad and off-topic) all finished by themselves, using at most 8 turns, 8 papers and 8 sections, and no section read reached 4k tokens. A call past its cap is refused with a message, and the model goes on with what it has. On the last turn, or once 32 sections are read, it may only submit. When a section is cut at 32,000 characters, the model is told which subsections hold the rest, if any.

How it works in the code: [`src/api/README.md`](src/api/README.md#how-context-search-works-context_searchpy).

**Example.** A research description with several relevant papers among the 112 of 2026-10-09, run in the API's container with `db` up, the day indexed and the Gemini key in place ([Setup](#setup)):

```bash
docker compose run --rm --no-deps api python context_search.py "I work on making LLM inference cheaper for long contexts: KV-cache memory, prefix caching, and sparse or linear attention."
```

What the model did:

| Turn | Level | What it did |
|---|---|---|
| 1 | 2 | Opened 5 papers whose abstracts are about KV caches, prefix caching or linear attention |
| 2 | 2, 3 | Opened 2 less certain ones (a sequence model, speculative decoding), and read the introductions of 2 of the 5 |
| 3 | 3 | Read the abstracts of 2 more of the 5 |
| 4 | 2 | Opened 2 more candidates (mixed precision for prefill, token compression for 3D models) |
| 5–7 | 3 | Read 6 more sections of the 5 papers: abstract, introduction, background, related work |
| 8 | | Submitted the 5 papers, each with a reason and the passages behind it |

It read about 9,200 tokens of paper text, out of ~2.2M for the whole day, and left the 4 less certain papers out after their outlines.

| Rank | Paper | The model's reason (shortened) | Passages cited |
|---|---|---|---|
| 1 | Adaptive DHiSparse: Speculative Decoding over a Load-Adaptive KV Hierarchy | KV-cache memory exhaustion in long-context serving, met with speculative decoding over a load-adaptive hierarchical sparse KV cache | 6, 1. Introduction and 2.1 |
| 2 | KV-Repurpose: A Testbed for Evaluating Non-Prefix KV-Cache Reuse | Extends vLLM's prefix caching to reuse KV caches beyond exact prefixes, raising cache hit rates and cutting time to first token | 3, 1 Introduction |
| 3 | Learnable Low-Rank Polynomial Sketch for Effective Linear Attention | Linear attention: linear instead of quadratic cost in sequence length, with little approximation error | 5, Abstract and 2 Preliminaries |
| 4 | Taking Tokenization off the Host for Agentic LLM Serving | With prefix caching, tokenization becomes the time-to-first-token bottleneck; a GPU tokenizer speeds it up | 4, Abstract and 1 Introduction |
| 5 | S³R: Fast and Faithful RL Rollouts via Self-Sparse Speculative Decoding | Sparse-attention drafting with exact verification, cutting KV-cache traffic in long-context generation | 3, Abstract and 2 Related Work |

The log line gives the request's length (not its text), the turns and tools used, the tokens and the time: 8 turns, 365,364 input tokens (292,263 of them from Gemini's cache), 1,384 output tokens, 22.1 s.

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

**Compared with `/search`**, on the same day, for 5 illustrative requests that we chose and judged ourselves (no relevance labels yet). For `/search`, each paper's best chunk among its top 50, as the app's digest uses it:

| Request | `/search` | `/context-search` | Turns, time, cost |
|---|---|---|---|
| "models that figure out what words mean just by looking at pictures" (the [Retrieval example](#retrieval-example)) | The right paper first, then 4 unrelated ones found by keyword search alone | Only the right paper, after reading its introduction | 3, 6 s, $0.04 |
| A research description: what visual training alone teaches a model about words | The right paper first, then 4 weak matches | Only the right paper, after reading its introduction (in an earlier run: after also opening 3 other candidates) | 3, 6 s, $0.04 |
| Long-context inference (above) | These 5 papers in another order | The same 5 papers, as in the 5 runs before this one (the order of the first two varies) | 8, 22 s, $0.08 |
| "I study protein structure prediction with diffusion models for drug discovery." | A diffusion paper with a protein experiment first, then 4 with no protein work | Only that paper, after going straight from its outline to "4.4 Protein sequence and structure" | 3, 6 s, $0.04 |
| "I study coral reef ecology and how ocean acidification affects reef fish." (no such paper that day) | 5 papers anyway: both searches always return their closest chunks | None, here and in the 5 runs before | 1, 15 s, $0.04 |

- **On these requests, the two agree on what is relevant:** the same first paper on the 4 requests that have one, the same five on the broad request.
- **The LLM adds judgment:** it returns only what is relevant, possibly nothing, and gives a reason with the passages behind it.
- **It costs time and money:** 6–22 s and $0.04–0.08 per request here (3–63 s and $0.02–0.11 over all 32 test requests), against ~0.4 s and no LLM call for `/search` (plus ~45 s when the GPU service has scaled to zero).
- **Which ranks better** is measured in Milestone 3, on held-out users with relevance labels, along with cost and latency.

**Cost and speed.** Each turn resends the whole conversation, starting with the 35k tokens of titles and abstracts, so input tokens dominate: 35k–365k per request above. Gemini reuses a repeated prompt from its cache when it can (0–80% of input tokens above), and cached tokens cost a tenth. At Gemini 3.8 Flash's prices until Dec 31, 2026 ($0.75 per million input tokens, $0.075 cached, $3.75 output, thinking included), the requests above cost $0.04–0.08; with no cache they would have cost $0.04–0.28. A request that used every cap could send up to ~3.1M input tokens if the sections it reads are prose, or ~4.8M if they are tables, which take more tokens per character (an estimate: 31 sections read on the second turn, then every turn resending them), about $2.30–3.60 with no cache; the largest of our 32 test requests sent 365k. Prices double on Jan 1, 2027.

**Switching model** is a change in `.env`: `LLM_MODEL=gemini-3.5-flash-lite`, for instance, costs 60% less per input token. The model must be served in `LLM_LOCATION`: Gemini 3.8 Flash is served in `us` but not in us-east4, where our GPU service runs. With `LLM_THINKING=low`, one turn took 3–15 s in our runs (the model thinks more on some turns than others); at Gemini's default level, one turn on a smaller prompt (13k tokens) took 15–31 s.

**Through the API**, while the app is running:

```bash
curl -X POST http://localhost:9000/context-search -H 'Content-Type: application/json' \
  -d '{"q": "I work on making LLM inference cheaper for long contexts", "limit": 5}'
```

It returns the papers (id, title, url, authors, date, reason, cited passages), the trace of tool calls, the token counts and the time. The request goes in the body, not the URL, because URLs are written to access logs: uvicorn's here, and Cloud Run's once the API is deployed (we checked that Cloud Run logs the full URL, query included). A request can hold a user's own words.

**Limits:**
- 8 headings of 2026-10-09, mostly appendices of result tables, hold more than 32,000 characters with no subheading below them. Only their first 32,000 characters can be read: 276 of the day's 9,749 chunks can't be reached.
- The model sees only the latest indexed day.
- Each request needs Google's servers: of 32 test requests, one failed with a network error while fetching the access token, and worked when run again (the API now answers 503 for such errors).

## Data and versions

All pipeline data lives in `data/` (mounted at `/data` in every container). Each run processes every cs.CL paper submitted on `RUMI_DAY` (112 on 2026-10-09); `RUMI_MAX_PAPERS` caps it for quick tests. Dates are the papers' submission day, so re-running a day rewrites the same files.

| Layer | Path | Contents |
|---|---|---|
| raw | `raw/<source>/<day>/` | Downloads exactly as received (API responses, HTML, PDF) |
| normalized | `normalized/items/<source>/<day>.jsonl` | One `Item` per line (title, abstract, authors, …) |
| derived | `derived/chunks/<day>.jsonl`, `derived/figures/<day>.jsonl` | Chunks to embed; figures (caption, and the image's arXiv address or a file path) |
| manifests | `manifests/<step>/<run_id>.json` | One per step run |

The database tables (`items`, `chunks`) live in the Docker volume `pgdata`, not in `data/`.

**Which data version each container used** is recorded in a manifest that every successful step run writes, and never overwrites. This one is from the 2-paper run in [Pipeline](#pipeline) (checksums shortened):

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
    {"path": "derived/chunks/2026-10-09.jsonl", "sha256": "afbb2ee6…", "records": 267},
    {"path": "derived/figures/2026-10-09.jsonl", "sha256": "15cce95e…", "records": 7}
  ]
}
```

- `code_version` is the git commit the image was built from (`-dirty` if there were uncommitted changes).
- Each file is identified by its checksum. A folder, such as a day of raw downloads, gets one checksum covering all its files. A step's input checksums are the output checksums of the run that wrote those files, so the manifests chain back to the raw downloads.
- What each container reads, and the versions it records in `params`:

  | Container | Reads | `params` |
  |---|---|---|
  | `ingest_papers` | arXiv: the day's listing, then each paper at the version listed (`<id>v<n>`), so a re-run gets the same files even if the authors post a new version. It has no input file: the checksum of the raw folder it writes pins down what it downloaded | Day, categories, `max_papers` |
  | `process_papers` | The items file and raw folder written by `ingest_papers` | Tokenizer (model and revision), chunking settings, Docling version |
  | `index` | The items and chunks files | Embedding model, revision, dtype, dimensions, and the GPU service it used (URL, GPU, code version). Its outputs are row counts, not files |

- Every record, and every database row, carries the `run_id` of the run that wrote it, so any output leads to its manifest:

  ```bash
  ls -t data/manifests/index/ | head -1                                         # the latest index run
  docker compose exec db psql -U rumi -c "SELECT DISTINCT run_id FROM chunks"   # the run that loaded the rows
  ```

- Because of that `run_id`, a re-run writes new checksums even when the content is the same.
- The three manifests of a whole-day run, and how their checksums link the steps: [`docs/pipeline-run/`](docs/pipeline-run/#which-data-each-step-used).
- Fixed training and evaluation datasets (Milestone 3) will be versioned with DVC.

## Development

**Add a Python service:**

```bash
cp -R templates/python-service src/<name>
# replace my_step / my-step with <name> in its Dockerfile, pyproject.toml, main.py and README.md
cd src/<name> && uv lock
```

Then add it to `docker-compose.yml` and to the table in [Pipeline](#pipeline), and add a `make test` line for it:

```yaml
  <name>:
    build:
      context: ./src                                 # so the image can include common/
      dockerfile: <name>/Dockerfile
      args: { GIT_COMMIT: "${GIT_COMMIT:-unknown}" } # the code version in its manifests
    env_file: .env
    volumes: ["./data:/data", "../secrets:/secrets:ro"]
    depends_on:                                      # start after the step before it succeeds
      <previous_step>: { condition: service_completed_successfully }
```

**Rules every service follows:**
- Python 3.12 with uv, one container per step, running as a non-root user.
- Services import only `rumi_common` and their own code, never another service.
- Data paths come from `rumi_common.paths`, and every step run writes a manifest.
- Secrets are never committed: they live in `../secrets/`, mounted read-only at `/secrets`.

**Checks:** `make test` runs the tests (add a line for each new service) and `make lint` checks style with ruff. CI runs both on every pull request.
