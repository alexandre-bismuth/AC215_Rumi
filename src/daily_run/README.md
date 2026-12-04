# daily_run

Each day's edition, fetched and loaded in the cloud: one Cloud Run job per pipeline step, started in order by the GitHub workflow [`daily-run.yml`](../../.github/workflows/daily-run.yml). An edition is what arrived from the run's hour the day before to that hour on the day: `RUN_TIME` in `rumi_common/days.py`, 8:00 am Eastern.

## Turning it on

The workflow does nothing in the cloud until the repository variable `DAILY_RUN` is `on` (Settings → Secrets and variables → Actions → Variables). Until then, a push builds nothing and the schedule runs nothing. The **Run button** always works, so the first runs can be made by hand.

## When it runs

Each morning, for today's edition (Eastern date), so the front page is complete by 10:30:

1. `ingest-papers` → `process-papers` → `index` → `index --prune`;
2. every source (`ingest-hn`), for the edition and again for the edition before, since points are young when first read;
3. `load-posts` for both editions.

GitHub's schedules are in UTC, so the workflow starts three times a morning: 7:03, 8:03 and 10:03 Eastern in winter, and 8:03, 9:03 and 11:03 in summer. `run.py --scheduled` makes them one run:
- **Before `RUN_TIME`** (8:00 am Eastern, `rumi_common/days.py`), it does nothing.
- **After it,** it runs only what isn't done yet for today. The papers are done once `index` has succeeded for the day; the posts, once `load-posts` has.
- **So the 8:03 start runs the edition,** and the later ones do nothing, or recover a morning that GitHub skipped or that failed.

**To recover by hand:** press Run. arXiv's feed holds one batch, replaced each weekday soon after midnight Eastern, so an edition's papers can be fetched until then. Friday's can be fetched until Monday soon after midnight. A day already fetched can be run again at any time from its saved files.

**To move the hour:** change `RUN_TIME`, then the workflow's `cron` line. GitHub can't read a setting there; `tests/test_workflow.py` fails until the two agree, in winter and in summer.

The **Run button** (Actions → Daily run → Run workflow) takes:
- an edition (empty: today);
- the steps (`all`, `papers` or `posts`);
- a number of papers for a test: only `ingest-papers` and `process-papers` run, on that many papers, so nothing reaches the database or counts as done;
- whether to build the images and update the jobs first.

What a failure does:
- **Papers never wait on posts.** A failing paper step skips the paper steps after it; a failing source skips nothing.
- **The workflow fails at the end,** once every step that could run did, and GitHub emails the failure.
- **A weekday with no arXiv batch fails** `ingest-papers` (an arXiv holiday). Saturday's and Sunday's editions are empty and succeed.
- **GitHub may start a schedule some minutes late,** or skip it when busy. The later starts are for that.
- **In a public repository,** GitHub turns schedules off after 60 days without activity. This repository is private today.

## The jobs

| Job | Image (folder) | Size | Time limit | Database |
|---|---|---|---|---|
| `ingest-papers` | `ingest_papers` | 1 CPU, 1 GiB | 45 min, retried once (17 min 48 s for 473 papers) | |
| `process-papers` | `process_papers` | 4 CPU, 16 GiB | 90 min (35 to 50 expected) | |
| `index` | `index` | 2 CPU, 4 GiB | 45 min (17 measured) | yes |
| `ingest-hn` | `ingest_hn` | 1 CPU, 1 GiB | 15 min, retried once (one or two requests) | |
| `load-posts` | `load_posts` | 1 CPU, 512 MiB | 10 min | yes |

If every step used its whole limit, a run would take 312 minutes. The workflow allows 340, under GitHub's 360 (`tests/test_jobs.py` checks it).

Every job ([`jobs.py`](jobs.py)):
- runs as `rumi-daily-run`, which may only read and write the bucket, connect to `rumi-db`, read its password and call `embed`;
- has the bucket `gs://rumi-ac215-data` mounted at `/data`, laid out as `rumi_common/paths.py` says, as `./data` is in Compose;
- reads days as editions (`RUMI_DAY_KIND=edition`), and gets `RUMI_DAY` from each run, never from its settings;
- reaches the database as the live API does, if it needs it: the Cloud SQL socket, and the secret `rumi-db-password` as the file `/secrets/postgres_password`.

Settings that aren't in the repository: arXiv's contact address is the repository secret `ARXIV_CONTACT_EMAIL`. `EMBED_MODEL` and `EMBED_MODEL_REVISION` are repository variables, unset for the base model that `embed` serves.

**Images.** When a step's code changes on main, the workflow runs CI, builds each job's image from the same Dockerfile as Compose, tags it with the commit (`us-east4-docker.pkg.dev/rumi-ac215/rumi/<job>:<commit>`), pushes it, and updates the jobs to use it. A run never builds anything.

## Sources

A source of posts is one line in `SOURCES` ([`run.py`](run.py)) and one job in [`jobs.py`](jobs.py), named like its folder.

## Four editions of passages in the database

The database runs on a machine with 0.6 GB of memory, so after each load `index --prune` deletes the passages (chunks) of the items older than the newest 4 editions with papers, all but one per item: its vote passage, which a reader's 👍/👎 on it adds to their profile, so votes on older papers keep counting. Weekend editions have no papers, so on Monday the passages go back to Wednesday's. Everything else stays: the items, their item vectors (so an older item can still be related), figures, posts, and every file in the bucket, vectors included, so an older day can be loaded again without the GPU. Which reader does what with an older item: [`index`'s README](../index/README.md).

- It never runs after a failed paper step, refuses while an item is dated after today, and deletes nothing while fewer than 4 editions have papers.
- It runs `VACUUM (ANALYZE)` after deleting: in 12 simulated mornings left to autovacuum, autovacuum never ran and `chunks` doubled (2,061 MB, 371,444 dead rows). The table's indexes still grow about 5 MB a day (the vote passages left on old index pages keep them from emptying): years on the 10 GB disk. `REINDEX TABLE CONCURRENTLY chunks`, run by hand at a quiet time, gives the space back; one cancelled midway leaves `_ccnew` indexes to drop by hand.
- Its own time limit is 10 minutes (`PRUNE_MINUTES`, not `index`'s 45). Measured inside 600 MB and 1 CPU, editions of 45,000 passages, 12 mornings of load then prune: loads 5.0 to 7.5 s, prunes 1 to 5 s. Once the window was full, `chunks` grew from 944 to 1,014 MB on disk in 7 days, mostly its indexes; the vote passages themselves add about 4 MB an edition (1.5 GB a year).

The other deletes are `index` and `load_posts` replacing one source's day when it is run again.

## Run and test

```bash
cd src/daily_run && uv run pytest --cov               # tests
uv run python run.py --day 2026-12-03 --dry-run       # the commands a run would start
uv run python jobs.py --tag <commit> --dry-run        # the commands that create or update the jobs
```
