# ingest_papers

First step of the Rumi pipeline. For one **submission day** and a list of arXiv categories, it downloads the papers from arXiv and writes one normalized `Item` per paper. The next step, `process_papers`, turns the full text into chunks and figures without going back to the network.

## Run

```bash
docker compose run --rm --build ingest_papers   # in Docker (or `make run` for the whole pipeline)
cd src/ingest_papers && uv run pytest           # tests, no network
# Outside Docker:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 ARXIV_CONTACT_EMAIL=you@example.edu \
  uv run python main.py --max-papers 20
```

## Configuration

| Variable (in `.env`) | Meaning |
|---|---|
| `RUMI_DAY` | The UTC submission day to fetch (`YYYY-MM-DD`) |
| `ARXIV_CONTACT_EMAIL` | Contact address sent in the User-Agent, as arXiv asks |

| Option | Meaning |
|---|---|
| `--categories` | arXiv categories, e.g. `cs.CL cs.LG` (default `cs.CL`) |
| `--max-papers N` | Keep only the N newest papers (quick tests) |
| `--skip-figures` | Don't download figure files |
| `--refresh-listing` | Query the API again even if the listing is already saved |

## Inputs and outputs

Reads: the arXiv API (`export.arxiv.org/api/query`) and `arxiv.org/html|pdf/<id>v<n>`.

| Layer | Path | Content |
|---|---|---|
| raw | `raw/arxiv/<day>/listing/<category>_<start>.xml` | API responses, saved unchanged |
| raw | `raw/arxiv/<day>/html/<id>.html` | The paper's HTML version |
| raw | `raw/arxiv/<day>/html/<id>/<file>` | Figure files (PNG, SVG, …) the HTML refers to |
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
| `main.py` | `run_day()`: listing → full text → figures → Items → manifest |
| `arxiv_client.py` | The only code that calls arXiv: 3 s between requests, User-Agent, retries |
| `download.py` | Saves listing pages, HTML or PDF, and figure files; skips files already on disk |
| `normalize.py` | Parses the Atom XML and the HTML license line into `Item`s (no network) |
| `tests/` | Unit tests on a saved API response and a small arXiv-style HTML page, plus a whole run from saved files that fails on any request |

Data paths, the `Item` schema, JSONL writing and the run manifest come from `rumi_common` (`src/common`).

## Design choices

- **arXiv's rules for automated access.** At most one request every 3 seconds, for every request type, and a User-Agent with a contact address. All requests go through one client, so the limit can't be bypassed. Errors are retried 3 times with backoff (3, 6, 12 s). A 404 is not retried: it means "no HTML for this paper".
- **HTML first, PDF only as a fallback.** Most new papers have an HTML version (18/20 in our first sample). It converts about 15 times faster than a PDF and keeps the section structure.
- **Pinned versions.** We download `<id>v<n>`, the version the listing reported, so a re-run gets the same document even if the authors post v2. The `item_id` has no version (`arxiv:2610.13672`), so it never changes.
- **Idempotent.** Every file that already exists is skipped. A run that fails halfway can be restarted without asking arXiv again. `<day>` is the submission date we query, not the day we run, so re-runs land in the same folder.
- **Figure files are downloaded here.** Half of the figures in arXiv HTML (57 of 114 in our first sample) are SVG files referenced with `<object>`, which the converter in `process_papers` (Docling) doesn't pick up. Downloading them here also keeps `process_papers` offline.
- **License.** The arXiv API doesn't return a paper's license, but each HTML page shows it, so we store it from there. It decides whether we may display a paper's figures. PDF-only papers get `null` for now.
- **One paper failing doesn't stop the run.** Expected failures (network, disk, unparsable page) are logged and the paper is kept with `fulltext_format: null`. Any other error is a bug and stops the run, so no manifest is written for it.

## Known limits

- arXiv announces papers 1 to 3 days after submission (longer over weekends), and the API only contains announced papers. Fetching a day too early gives an incomplete listing; re-run later with `--refresh-listing`.
- The license of PDF-only papers needs arXiv's OAI-PMH interface (not done yet).
- A busy day in several categories means hundreds of papers and figure files at 3 s each: our 20-paper test took 10 minutes (175 figure files), so about 2.5 hours for 300 papers. Runs are meant to be done once per day and cached.
