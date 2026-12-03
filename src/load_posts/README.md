# load_posts

Loads a day's posts into Postgres, so a paper's page can show where it is discussed. A post is a pointer to an item that has its own page: a Hacker News story or a review about a paper or an announcement. It reads every source's files for the day, so **a new source needs no change here**.

## Run

```bash
docker compose run --rm load_posts          # in Docker, after the sources (not part of make run)
cd src/load_posts && uv run pytest --cov    # tests
# Outside Docker, with db running (docker compose up -d db):
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 \
  DATABASE_URL=postgresql://rumi@localhost:5432/rumi \
  POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password uv run python main.py
```

The tests that load into Postgres are skipped unless `TEST_DATABASE_URL` is set (CI sets it; `tests/test_main.py` shows how to start a database).

## Inputs and outputs

| | Where | Format |
|---|---|---|
| Reads | `normalized/items/<source>/<day>.jsonl`, for every source with a file that day | `Item` records; papers and announcements are skipped: they aren't posts |
| Reads | `derived/links/<source>/<day>.jsonl`, when the source wrote one | `ItemLink` records |
| Writes | Postgres table `posts` | one row per post: its source, kind, title, text, URL and `details` (author, points, comments, its own page; `{}` when the source gives none) |
| Writes | Postgres table `item_links` | one row per (post, paper): the relation, and how the link was found |
| Writes | `manifests/load_posts/<run_id>.json` | the files read, the posts per source, the sources that failed |

- **Re-running a day** replaces each source's posts of that day, and their links, in one transaction per source.
- **A source whose files are broken** (a record that doesn't fit its schema, the same link twice, a post with another source's id) keeps its old rows; the others are loaded, then the run fails so it is noticed.
- **A source whose file is gone** keeps the rows of its last run: only a file replaces them.
- **A day no source wrote** is an error: `RUMI_DAY` is wrong.
- **`posts` is apart from `items`:** `items` is the one place a paper or an announcement is described; a post only points to one.
- **To read the posts about a paper:** join `item_links` on `dst_item`. Both tables exist only once this step has run: a reader must treat a missing table as "no posts".

## Adding a source

A source is its own service, like [`ingest_hn`](../ingest_hn/). For one `RUMI_DAY` it writes:

1. `normalized/items/<source>/<day>.jsonl`: one `Item` per post, with `source` equal to the folder's name, an id `<source>:<id>` and a kind that isn't standalone (`post`, `review`, `comment`, `webpage`). `details` is a `PostDetails`, or nothing for a site with no author, points or comments.
2. `derived/links/<source>/<day>.jsonl`: one `ItemLink` per paper a post is about. [`rumi_common/links.py`](../common/rumi_common/links.py) finds them from a post's title, text and links (`link_post`), and reads the papers to match (`recent_papers`).
3. A run manifest.

## Configuration

| Variable | Meaning |
|---|---|
| `RUMI_DAY` | The day to load (`YYYY-MM-DD`), set in `.env` |
| `DATABASE_URL` | Postgres to load into, without the password; set in `docker-compose.yml` |
| `POSTGRES_PASSWORD_FILE` | File holding the database password (default `/secrets/postgres_password`) |

## Measured: the stories of 2026-10-09 to 10-16

The eight days `ingest_hn` saved for the papers of 10/09, loaded into an empty database (12/03):

| | |
|---|---|
| Posts loaded | 7, all from `hn` (0 to 2 a day) |
| Links loaded | 7: 5 by `url`, 2 by `title` |
| Papers with posts | 5, of which 3 are among our 112 papers of 10/09; one has 3 stories |
| Time | under a second a day |
