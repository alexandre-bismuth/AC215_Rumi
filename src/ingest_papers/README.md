# ingest_papers

First step of the Rumi pipeline. For one **submission day** and a list of arXiv categories, it downloads the papers from arXiv and writes one normalized `Item` per paper. The next step, `process_papers`, turns the full text into chunks and figures without going back to the network.

## Run

```bash
docker compose run --rm --no-deps ingest_papers   # in Docker, with the image from the last `make run`
cd src/ingest_papers && uv run pytest           # tests, no network
# Outside Docker:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 RUMI_MAX_PAPERS=20 ARXIV_CONTACT_EMAIL=you@example.edu \
  uv run python main.py
```

## Configuration

| Variable (in `.env`) | Meaning |
|---|---|
| `RUMI_DAY` | The UTC submission day to fetch (`YYYY-MM-DD`) |
| `RUMI_MAX_PAPERS` | Keep only the N newest papers of the day (all categories together), for quick tests; empty means the whole day |
| `ARXIV_CONTACT_EMAIL` | Contact address sent in the User-Agent, as arXiv asks |

| Option | Meaning |
|---|---|
| `--categories` | arXiv categories (default `cs.CL cs.LG cs.AI cs.IR stat.ML`); a paper listed in several is fetched once |
| `--refresh-listing` | Query the API again even if the listing is already saved |

## Inputs and outputs

Reads: the arXiv API (`export.arxiv.org/api/query`) and `export.arxiv.org/html|pdf/<id>v<n>`.

| Layer | Path | Content |
|---|---|---|
| raw | `raw/arxiv/<day>/listing/<category>_<start>.xml` | API responses, saved unchanged |
| raw | `raw/arxiv/<day>/html/<id>.html` | The paper's HTML version |
| raw | `raw/arxiv/<day>/pdf/<id>.pdf` | Only for papers without HTML |
| normalized | `normalized/items/arxiv/<day>.jsonl` | One `Item` per paper |
| manifest | `manifests/ingest_papers/<run_id>.json` | Parameters, output checksums, code version |

An `Item` looks like this (abridged):

```json
{"item_id": "arxiv:2610.13672", "kind": "paper", "source": "arxiv",
 "title": "Inject a Turn, Not a Token: …", "text": "<abstract>",
 "url": "https://arxiv.org/abs/2610.13672", "published_at": "2026-10-09T14:37:51Z",
 "run_id": "ingest_papers-20261016T190000Z", "schema_version": "1",
 "details": {"authors": ["Jiwon Jeon", "…"], "categories": ["cs.CL", "cs.AI"], "primary_category": "cs.CL",
             "version": 1, "fulltext_format": "html", "license": "CC BY 4.0"}}
```

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: listing → full text → Items → manifest |
| `arxiv_client.py` | The only code that calls arXiv: 3 s between API requests and 1 s between downloads, User-Agent, retries |
| `download.py` | Saves listing pages and HTML or PDF; skips files already on disk |
| `normalize.py` | Parses the Atom XML and the HTML license line into `Item`s (no network) |
| `tests/` | Unit tests on a saved API response and a small arXiv-style HTML page, plus a whole run from saved files that fails on any request |

Data paths, the `Item` schema, JSONL writing and the run manifest come from `rumi_common` (`src/common`).

## Design choices

- **Which categories.** NLP and machine learning (cs.CL, cs.LG, cs.AI), plus retrieval (cs.IR) and statistical ML (stat.ML). Counted with the API over one week (2026-11-12 to 11-18), with papers listed in several categories counted once: cs.CL alone gives 69 papers a day; cs.LG adds 146 and cs.AI 101; cs.IR and stat.ML add only 12 together, since most of their papers are also in cs.LG. In all, **327 papers a day on average, from 183 (a Saturday) to 442 (a Monday)**. cs.CV would add 92 more a day (+28%); it is left out for now, since one day of these five (442 papers on 2026-11-16) already takes 724 MB in Postgres.
- **arXiv's rules for programs.** Everything comes from `export.arxiv.org`, the copy of arXiv set aside for programs; `arxiv.org` itself asks crawlers to wait 15 s between requests. We wait **3 s** between API requests (the API's rule) and **1 s** between full-text requests, below what arXiv suggests for programs (bursts of 4 requests per second, then 1 s of sleep), each counted from the end of the previous request, and send a User-Agent with a contact address. All requests go through one client, so the limits can't be bypassed. A failed request is retried after the wait arXiv asks for (`Retry-After`), or 15 s then 30 s. A 404 is not retried: it means "no HTML for this paper".
- **HTML first, PDF only as a fallback.** Most new papers have an HTML version (105 of the 112 cs.CL papers of 2026-10-09). It converts about 15 times faster than a PDF and keeps the section structure. For some papers without HTML, `export.arxiv.org` answers "429 Too Many Requests" instead of 404, even at 3 s between requests (4 papers of that day, in 3 runs), so an HTML request that keeps failing falls back to the PDF.
- **Pinned versions.** We download `<id>v<n>`, the version the listing reported, so a re-run gets the same document even if the authors post v2. The `item_id` has no version (`arxiv:2610.13672`), so it never changes.
- **Idempotent.** Every file that already exists is skipped. A run that fails halfway can be restarted without asking arXiv again. `<day>` is the submission date we query, not the day we run, so re-runs land in the same folder.
- **No figure files.** A paper's figures are separate files, about 9 per paper (175 of the 196 requests for our first 20 papers), but the app shows at most 3 per paper. So `process_papers` records each figure's arXiv address from the HTML, the app loads the images from there, and only the figures we show will be downloaded, later.
- **License.** The arXiv API doesn't return a paper's license, but each HTML page shows it, so we store it from there. It decides whether we may display a paper's figures. PDF-only papers get `null` for now.
- **One paper failing doesn't stop the run.** Expected failures (network, disk, unparsable page) are logged and the paper is kept with `fulltext_format: null`. Any other error is a bug and stops the run, so no manifest is written for it.

## Known limits

- arXiv announces papers 1 to 3 days after submission (longer over weekends), and the API only contains announced papers. Fetching a day too early gives an incomplete listing; re-run later with `--refresh-listing`.
- The license of PDF-only papers needs arXiv's OAI-PMH interface (not done yet).
- A whole day takes about 12 minutes: 12 min 25 s for the 442 papers of 2026-11-16 (the busiest day of the week we counted; 417 HTML, 23 PDF, 2 with neither, no 429). Each 429 arXiv sends for a paper without HTML costs up to 45 s of waiting (112 cs.CL papers of 2026-10-09 took 2 to 8 minutes for that reason). Runs are meant to be done once per day and cached.
