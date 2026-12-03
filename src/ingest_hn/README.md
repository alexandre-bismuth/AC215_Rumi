# ingest_hn

Finds the Hacker News stories that discuss papers, so a paper's page can show its discussion. For one **edition** (a day, from the daily run's hour the day before to that hour, `rumi_common/days.py`), it reads every story posted on HN in it (about 1,000), links each one to the papers it is about, and writes the stories as `Item`s (kind `post`) and the links as `ItemLink`s (relation `discusses`).

## Run

```bash
docker compose run --rm ingest_hn         # in Docker (not part of make run)
cd src/ingest_hn && uv run pytest --cov   # tests, no network
# Outside Docker, after ingest_papers has written the days it should match:
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-12 uv run python main.py
```

Points are read once, then saved: the daily run reads the edition before again with `--refresh`, once they have grown.

## Configuration

| Setting | Value | Why |
|---|---|---|
| `RUMI_DAY` (in `.env`) | the edition whose stories to read: from the daily run's hour (8:00 am Eastern) the day before to that hour on that day | |
| `--refresh` | ask the API again even if the day is saved | |
| `MIN_POINTS` | 10 | A story linking to a paper we don't have is kept only with 10 points or more: the top 10% of research stories, about 1 a day, and where the odds of reaching HN's front page jump |
| `PAPER_DAYS` | 7 | A story is matched against the papers of its day and the 7 days before: papers are discussed in the days after they come out |

Stories about one of our papers are always kept, whatever their points.

## How a story is linked to a paper

The rules are in [`rumi_common/links.py`](../common/rumi_common/links.py), shared with any other site whose posts discuss papers. Tried in this order; a story can link to several papers, and each link records its method:

| Method | Rule | Confidence |
|---|---|---|
| `url` | The story, or a link in its text, points to a paper page: `arxiv.org/abs|pdf|html/<id>` (any version), `alphaxiv.org/abs|overview/<id>`, `huggingface.co/papers/<id>` | 1 |
| `id_in_text` | Its title or text names the id: `arXiv:2610.13252`, or a bare `2610.13252` when it is one of our papers (a bare number could be anything) | 1 |
| `title` | Its title matches one of our papers' titles: lowercase, without LaTeX, brackets (`[pdf]`) or punctuation, and without "Show HN:" (removed here, in `main.py`), then a [rapidfuzz](https://github.com/rapidfuzz/RapidFuzz) ratio of 95 or more. Only for titles of 5 words or more: short titles ("Scaling Laws") match unrelated papers | the ratio ÷ 100 |

A `url` or `id_in_text` link can point to a paper we don't have (another day or field); a `title` link only finds our papers.

## Inputs and outputs

Reads: [Hacker News's search API](https://hn.algolia.com/api) (Algolia; free, no key), and `normalized/items/arxiv/<day>.jsonl` for the day and the 7 before it.

| Layer | Path | Content |
|---|---|---|
| raw | `raw/hn/<day>/stories_<start>_<end>.json` | The API's answers, unchanged, with the time they were fetched. One request returns at most 1,000 stories: a busier day is asked in two halves |
| normalized | `normalized/items/hn/<day>.jsonl` | One `Item` per story kept: `hn:<id>`, kind `post`, with `PostDetails` (author, points, comments, its HN page, when they were read) |
| derived | `derived/links/hn/<day>.jsonl` | One `ItemLink` per (story, paper): `discusses`, the method and its confidence |
| manifest | `manifests/ingest_hn/<run_id>.json` | Parameters, the papers files read, output checksums, code version |

## Measured: the papers of 2026-10-09

Run on the stories of 10/09 to 10/16 against the 112 papers of 10/09 (Hacker News, read 11/29):

| | |
|---|---|
| Stories read | 8,093 (685 to 1,217 a day; 5 of the 8 days took two requests) |
| Stories kept | 7: 5 about our papers, 2 with 10+ points about papers we don't have (282 and 18 points) |
| Our papers with a discussion | **3 of 112 (2.7%)**: one with 3 stories, two with 1 |
| Links by method | `url` 5, `title` 2 (similarities 1.0 and 0.978), `id_in_text` 0 |
| Links checked by hand | 7 of 7 right |

- **Few papers are discussed,** as expected: research stories are rare on HN (about 1 a day reaches 10 points).
- **Keeping our papers' stories whatever their points matters:** all 5 stories about our papers had 2 to 8 points, so a 10-point rule alone would have shown none.
- **Title matching finds stories a URL wouldn't:** 2 of the 5 linked to GitHub or a blog, not to arXiv.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: stories → links → Items, ItemLinks → manifest. `link_story()` gives a story to the shared linker |
| `hn_client.py` | The only code that calls HN: one request per day (or half day), retries on 429 and 5xx, saves each answer |
| `tests/unit/` | A story through the linker, the client against a fake API (saving, reuse, splitting, retries), and a whole run from a saved day that fails on any request |
