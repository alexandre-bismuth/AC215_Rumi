# daily_run

Each day's edition, fetched and loaded in the cloud: one Cloud Run job per pipeline step, started in order by the GitHub workflow [`daily-run.yml`](../../.github/workflows/daily-run.yml). An edition is what arrived from 9:30 am Eastern the day before to 9:30 am Eastern (`rumi_common/days.py`).

## When it runs

| Schedule (Eastern) | Steps | Why then |
|---|---|---|
| 03:07 | `ingest-papers` → `process-papers` → `index` | arXiv's feed holds the edition's papers from about 00:20, so the front page has them well before morning |
| 09:33 | every source (`ingest-hn`), for the edition and again for the edition before → `load-posts` for both → `retention` | The edition's window closes at 9:30; points are young when first read, so the edition before is read again |

The **Run button** (Actions → Daily run → Run workflow) takes an edition (empty: today), the steps (`all`, `papers` or `posts`), and whether to build the images and update the jobs first.

- **Papers never wait on posts.** A failing paper step skips the paper steps after it; a failing source skips nothing. The workflow fails at the end, once every step that could run did, and GitHub emails the failure.
- **A weekday with no arXiv batch fails** `ingest-papers` (the feed isn't rebuilt yet, or an arXiv holiday); Saturday's and Sunday's editions are empty and succeed. After a failed night, press Run with the steps `papers`.
- GitHub may start a schedule some minutes late. Its schedules are in UTC: move both an hour earlier when the clocks go forward (2027-03-14).

## The jobs

| Job | Image (folder) | Size | Time limit | Database |
|---|---|---|---|---|
| `ingest-papers` | `ingest_papers` | 1 CPU, 1 GiB | 1 h, retried once | |
| `process-papers` | `process_papers` | 4 CPU, 16 GiB | 3 h | |
| `index` | `index` | 2 CPU, 4 GiB | 1 h | yes |
| `ingest-hn` | `ingest_hn` | 1 CPU, 1 GiB | 30 min, retried once | |
| `load-posts` | `load_posts` | 1 CPU, 512 MiB | 30 min | yes |
| `retention` | `daily_run` (this folder) | 1 CPU, 512 MiB | 30 min | yes |

Every job ([`jobs.py`](jobs.py)):
- runs as `rumi-daily-run`, which may only read and write the bucket, connect to `rumi-db`, read its password and call `embed`;
- has the bucket `gs://rumi-ac215-data` mounted at `/data`, laid out as `rumi_common/paths.py` says, as `./data` is in Compose;
- gets `RUMI_DAY` from each run, never from its settings;
- reaches the database as the live API does, if it needs it: the Cloud SQL socket, and the secret `rumi-db-password` as the file `/secrets/postgres_password`.

Settings that aren't in the repository: arXiv's contact address is the repository secret `ARXIV_CONTACT_EMAIL`. `EMBED_MODEL` and `EMBED_MODEL_REVISION` are repository variables, unset for the base model that `embed` serves.

**Images.** When a step's code changes on main, the workflow runs CI, builds each job's image from the same Dockerfile as Compose, tags it with the commit (`us-east4-docker.pkg.dev/rumi-ac215/rumi/<job>:<commit>`), pushes it, and updates the jobs to use it. A run never builds anything.

## Sources

A source of posts is one line in `SOURCES` ([`run.py`](run.py)) and one job in [`jobs.py`](jobs.py), named like its folder.

## Retention

[`retention.py`](retention.py) deletes the passages (`chunks`) of the items of editions older than 21 days: the run of 12/24 deletes those of 12/03 and before. The newest day in the database keeps its passages whatever its age, so the front page's search always works. Nothing else is deleted: the item keeps its page, figures and discussion, and the bucket keeps its files, so a day can be indexed again. Re-running a day deletes the same rows.

## Run and test

```bash
cd src/daily_run && uv run pytest --cov               # tests; retention's need TEST_DATABASE_URL (tests/test_retention.py)
uv run python run.py --day 2026-12-03 --dry-run       # the commands a run would start
uv run python jobs.py --tag <commit> --dry-run        # the commands that create or update the jobs
```
