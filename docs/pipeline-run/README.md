# Pipeline run of 2026-10-19, and rerun of 2026-10-20

One `make run` of the whole pipeline on a full day of arXiv papers: the 112 cs.CL papers submitted on 2026-10-09. After a review, we fixed the chunking and re-ran its last two steps on the same downloads ([Rerun](#rerun-of-process_papers-and-index-2026-10-20)). This folder holds the logs and manifests of both, one paper traced from arXiv to search results, and screenshots of the running containers. Times are UTC, as in the logs.

## The run

- **Command:** `make run` from the repository root, on commit `96d6bbb` of `main`, with no uncommitted changes.
- **Settings (`.env`):** `RUMI_DAY=2026-10-09` and `RUMI_MAX_PAPERS=` (empty, so the whole day). `EMBED_URL` was not set, so `index` used the GPU service by default.
- **Machine:** an Apple M4 Pro laptop, with Docker Desktop given 14 CPUs and 8 GB of memory. Embeddings were computed on our `embed` service: one NVIDIA L4 GPU on Cloud Run, in us-east4.
- **Start:** 19:31:15. Building the images took 48 s, since most layers were cached from earlier builds.

| Step | Started | Took | Result | Log | Manifest |
|---|---|---|---|---|---|
| `ingest_papers` | 19:32:03 | 2 min 36 s | 112 papers: 105 as HTML, 7 as PDF, none failed | [log](logs/ingest_papers.log) | [manifest](manifests/ingest_papers-20261019T193203Z.json) |
| `process_papers` | 19:34:43 | 5 min 57 s | 10,197 chunks and 735 figures, no paper failed | [log](logs/process_papers.log) | [manifest](manifests/process_papers-20261019T193443Z.json) |
| `index` | 19:40:49 | 8 min 40 s | 112 papers and 10,197 embedded chunks in Postgres | [log](logs/index.log) | [manifest](manifests/index-20261019T194049Z.json) |

Each step exited with code 0, and the next one started only after that. The three logs are the containers' own output, saved after the run with `docker compose logs --no-color --no-log-prefix <step>`.

- **`ingest_papers`:** the day's listing from the arXiv API (one page) and 2 of the papers were already in `data/raw/` from an earlier test run, so it reused them and downloaded the other 110 papers, 1 s apart. No request had to be retried.
- **`process_papers`:** an HTML paper took 0.6 s (median of 105). The 7 papers that only have a PDF took 8 to 78 s each, 4.6 minutes in all. Docling printed one warning, twice, while cutting long tables in paper 2610.14397: it repeats a table's header rows at the start of each piece, but these headers (456 and 460 tokens) did not fit in a chunk (441 tokens left), so it kept them only in the first pieces. The largest chunk of the day has 475 tokens, under the 512 limit.
- **`index`:** 47 s to start the GPU service from zero (`embed ready in 47 s: Qwen/Qwen3-Embedding-0.6B in bfloat16 on NVIDIA L4`), 7 min 38 s to embed the 2,841,300 tokens (6,204 tokens/s), and 14 s to load Postgres.
  - The chunks went in 40 batches of up to 256. Half took 7 s or less, but 9 took 16 to 40 s.
  - That is under half the 13,800 tokens/s measured on 2026-10-18; the rerun below went at 14,069 tokens/s, so this run's GPU service was slow for a reason we haven't found.

## Rerun of `process_papers` and `index` (2026-10-20)

A review of the 10,197 chunks found three kinds of junk, which we now drop (commit `728c707`):
- **Code listings copied in base64.** arXiv's HTML gives each code listing a download link holding the whole listing in base64, which ended up in the text: 327 chunks of 10 papers were mostly base64, 5% of the tokens embedded. The listing's own lines are kept.
- **Exact repeats:** 31 chunks repeated another chunk of the same paper, from long tables whose pieces repeat the same header.
- **Near-empty chunks:** 24 chunks with fewer than 20 letters or digits, such as a citation split from its sentence ("Di et al. (2019) .").

We then ran the two steps again, one after the other, on the same items and downloads, with `docker compose run --rm --no-deps process_papers`, then `index` (images built from `728c707`, no uncommitted changes):

| Step | Started | Took | Result | Log | Manifest |
|---|---|---|---|---|---|
| `process_papers` | 00:31:56 | 5 min 22 s | **9,749 chunks** (2,672,492 tokens; median 287, max 475) and 735 figures, no paper failed | [log](logs/process_papers-rerun.log) | [manifest](manifests/process_papers-20261020T003156Z.json) |
| `index` | 00:37:27 | 3 min 33 s | 112 papers and 9,749 embedded chunks in Postgres | [log](logs/index-rerun.log) | [manifest](manifests/index-20261020T003727Z.json) |

- **`process_papers`:** HTML papers took 0.6 s each (median), the 7 PDF-only papers 7 to 69 s, 4.2 minutes in all. Docling printed the same table-header warning as before, for paper 2610.14397.
- **`index`:** 15 s to start the GPU service, 190 s to embed the 2,672,492 tokens (14,069 tokens/s), 8 s to load Postgres. The load replaced the day's rows in one transaction.
- **Afterwards:** no chunk is mostly base64, repeated, or near-empty. The median chunk went from 292 to 287 tokens and the largest is still 475. The paper traced below keeps its 179 chunks.

The search below, the retrieval example and the in-context retrieval example in the main README were run again on this index.

## Which data each step used

The manifests link the steps. Each one records the checksum (SHA-256) of every file a step read and wrote, so a step's inputs match the outputs of the run before it:

| Data | Written by | Read by | Records | SHA-256 |
|---|---|---|---|---|
| `raw/arxiv/2026-10-09/` (the downloads) | `ingest_papers` | `process_papers` | 112 papers | `1446cc69…` |
| `normalized/items/arxiv/2026-10-09.jsonl` | `ingest_papers` | `process_papers`, `index` | 112 | `d40c06cd…` |
| `derived/chunks/2026-10-09.jsonl` | `process_papers` | `index` | 10,197, then 9,749 in the rerun | `e59c88bc…`, then `cc267301…` |
| `derived/figures/2026-10-09.jsonl` | `process_papers` | (the app, later) | 735 | `7323d129…`, then `93025745…` (the same figures, with the rerun's `run_id`) |
| Postgres tables `items` and `chunks` | `index` | `api` | 112 and 10,197 rows, then 112 and 9,749 | (row counts) |

- The manifests of the first run record the code version `96d6bbb`, those of the rerun `728c707`. The rerun's `process_papers` read the same items and downloads (`d40c06cd…`, `1446cc69…`) as the first run's.
- `process_papers` also records the tokenizer revision, the chunking settings and the Docling version.
- `index` also records the embedding model and its revision, `bfloat16`, and the GPU service it used: its URL, the NVIDIA L4, and that service's own code version, `927c0c0`.

## One paper, from arXiv to search results

We traced *Vision Transformers Learn Word Meaning from Images Alone*, by Anders Gjølbye, Sebastian Ray Mason, Stella Frank and Lars Kai Hansen ([arXiv:2610.13252v1](https://arxiv.org/abs/2610.13252v1)).
- It is under the CC BY 4.0 license, which allows copying excerpts here with credit to the authors.
- It is also the paper of the [retrieval example](../../README.md#retrieval-example).

| Stage | File | What it holds |
|---|---|---|
| Input: the arXiv API | [`sample/1-arxiv-entry.xml`](sample/1-arxiv-entry.xml) | The paper's entry in the day's listing, exactly as arXiv sent it |
| Input: the full text | not copied | The paper's HTML version, [arxiv.org/html/2610.13252v1](https://arxiv.org/html/2610.13252v1), saved by `ingest_papers` as `raw/arxiv/2026-10-09/html/2610.13252.html` (924 KB) |
| `ingest_papers` output | [`sample/2-item.json`](sample/2-item.json) | Its `Item`: title, abstract, authors, categories, license, and `"fulltext_format": "html"` |
| `process_papers` output | [`sample/3-chunks-sample.jsonl`](sample/3-chunks-sample.jsonl) | Chunks 1 to 3 in full: the abstract and the start of the introduction. Chunk 0 is the title block, with the authors and their affiliations |
| | [`sample/3-chunks-all.tsv`](sample/3-chunks-all.tsv) | All 179 chunks: id, number of tokens and section, without the text |
| | [`sample/4-figures.jsonl`](sample/4-figures.jsonl) | Its 6 figures: label, caption and the image's address on arXiv |
| `index` output | [`sample/5-postgres.txt`](sample/5-postgres.txt) | Its row in `items`, and chunks 1 to 3 in `chunks` with their 1,024-dimension embeddings, queried with `psql` after the rerun |

A chunk, as `process_papers` writes it (text shortened here). `text_for_embedding` adds the title and the section in front, so that the embedding knows where the passage comes from:

```json
{
  "chunk_id": "arxiv:2610.13252#c0002",
  "item_id": "arxiv:2610.13252",
  "section_path": ["1 Introduction"],
  "text": "Can knowledge of semantic relations among words emerge in models trained on images alone? …",
  "text_for_embedding": "Vision Transformers Learn Word Meaning from Images Alone > 1 Introduction\nCan knowledge of semantic relations among words emerge in models trained on images alone? …",
  "n_tokens": 200,
  "run_id": "process_papers-20261020T003156Z"
}
```

**The search at the end.** Right after the run, we asked the running API the question from the retrieval example:

```bash
curl 'http://localhost:9000/search?q=models+that+figure+out+what+words+mean+just+by+looking+at+pictures&limit=5'
```

All 5 results are chunks of this paper, with its abstract (chunk 1) first: the same ranking as in the retrieval example. The `api` container logged, after the first run and after the rerun:

```text
2026-10-19 19:50:34,264 search: query of 66 characters: embedded in 0.65 s, searched in 0.202 s, 5 results: ['arxiv:2610.13252#c0001', 'arxiv:2610.13252#c0038', 'arxiv:2610.13252#c0004', 'arxiv:2610.13252#c0010', 'arxiv:2610.13252#c0000']
2026-10-20 00:45:30,109 search: query of 66 characters: embedded in 0.39 s, searched in 0.080 s, 5 results: ['arxiv:2610.13252#c0001', 'arxiv:2610.13252#c0038', 'arxiv:2610.13252#c0004', 'arxiv:2610.13252#c0010', 'arxiv:2610.13252#c0000']
```

## Screenshots

These are from the first run (2026-10-19); the rerun used `docker compose run`, one step at a time.

**During the run** (19:40): `ingest_papers` has exited, `process_papers` is running (388% CPU, close to 4 of the 14 CPUs), and `index` waits for it to finish. `db`, `api` and `frontend` are up, with their ports.

![Docker Desktop during the run](screenshots/containers-during-run.png)

**After the run** (19:50): the three steps have exited, and `db`, `api` and `frontend` keep running.

![Docker Desktop after the run](screenshots/containers-after-run.png)

The same, from `docker compose ps -a`, with the exit codes:

```text
NAME                    IMAGE                          STATUS                      PORTS
rumi-api-1              rumi-api                       Up 17 minutes               127.0.0.1:9000->9000/tcp
rumi-db-1               pgvector/pgvector:0.8.5-pg17   Up 17 minutes (healthy)     127.0.0.1:5432->5432/tcp
rumi-frontend-1         rumi-frontend                  Up 17 minutes               127.0.0.1:3000->3000/tcp
rumi-index-1            rumi-index                     Exited (0) 21 seconds ago
rumi-ingest_papers-1    rumi-ingest_papers             Exited (0) 15 minutes ago
rumi-process_papers-1   rumi-process_papers            Exited (0) 9 minutes ago
```

**The app** at http://localhost:3000 during the run, served by the `frontend` container. Its footer shows "API connected" when it reaches the `api` container.

![The onboarding page](screenshots/app-onboarding.png)
