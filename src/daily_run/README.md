# daily_run

Each morning's edition, fetched and loaded in GCP. **Cloud Scheduler** starts the **Cloud Workflow** `daily-run` at 8:03 am Eastern; the workflow runs one **Cloud Run job** per step, in order, and waits for each. GitHub only builds the images and updates the jobs, the workflow and the schedule ([`daily-run.yml`](../../.github/workflows/daily-run.yml)).

An edition is what arrived from the run's hour the day before to that hour on the day: `RUN_TIME` in `rumi_common/days.py`, 8:00 am Eastern.

## The run

[`run.py`](run.py) is its one definition: the steps, their groups and their settings. [`workflow.yaml`](workflow.yaml) only carries them out.

1. **Papers:** `ingest-papers` → `process-papers` → `process-papers --merge` → `index` → `index --prune`.
2. **Comments:** every source (`ingest-hn`) for the edition, then again for the edition before (points are young when first read); then `load-posts` for both.

The rules:
- **One step after another,** each reading what the steps before it wrote.
- **`process-papers` shares the papers between 4 tasks,** each on its own machine, at the same time: a task takes every 4th paper and writes its part. `process-papers --merge` then joins the parts into the two files `index` reads. A task that fails fails the step.
- **Papers never wait on the rest.** A failed paper step skips the paper steps after it; a failed source skips nothing.
- **The run fails at the end,** naming each step that failed or was skipped. That raises the alert "Rumi: daily run failed" ([`src/monitoring`](../monitoring/alerts.json)), emailed to the team.
- **One run at a time:** if another run is active, the later start stops before running anything.
- **A morning with no run** (the schedule missing, paused or refused) raises the alert "Rumi: daily run did not start" at about 8:40, once 24 h 30 min have passed with no start (a 24 h 30 min count that is zero or has no data, for 5 minutes).
- **A weekday with no arXiv batch fails** `ingest-papers` (an arXiv holiday). Saturday's and Sunday's editions are empty and succeed.

## When it runs

**At 8:03 am Eastern:** three minutes after the edition closes. Scheduler reads the time zone, so the hour holds in winter and summer. It follows `RUN_TIME`; there is no second place to change.

**Once more at 12:03 pm Eastern, if the morning failed.** A GitHub schedule in [`daily-run.yml`](../../.github/workflows/daily-run.yml) presses **Run** with no inputs: today's edition, resumed at the first step it hasn't finished, and nothing after a good morning. arXiv's API refused the 8:03 start on 12/10 and 12/11 and answered again later both days. GitHub's schedules are in UTC (1:03 pm in summer) and can start late. Only while `DAILY_RUN` is `on`.

**Any other failure is recovered by hand,** after the alert: most need a fix first. Press **Run** (Actions → Daily run → Run workflow). It starts in GCP and returns at once. Its inputs:
- **the edition** (empty: today, Eastern);
- **every step**, even those done (by default it resumes where the edition stopped);
- **a number of papers, for a test:** only `ingest-papers`, `process-papers` and its merge run, on that many papers of today's edition (8 or more: with fewer a task holds one paper, and one paper that fails then stops its task), in the bucket's own folder `test/`, so a test never replaces an edition's files (a 1-paper test of 12/03 replaced its converted papers). The folder starts empty, so it lists from arXiv's live feed: a past edition can't be tested. Nothing reaches the database, and resuming ignores it;
- **whether to build and deploy first.**

**Resuming:** a start reads the jobs' own execution records. A step is done when its latest execution, for its day and arguments, succeeded (every task of it) and started after the step before it ended. Tests are left out. So a failed `index` resumes at `index`, and the comments loaded before it are loaded again, since they found no paper of the day to link to. An edition converted by one task (12/08's and those before) has no merge on record: start it with every step.

**arXiv's feed** holds one batch, replaced each weekday soon after midnight Eastern: an edition's papers can be fetched until then (Friday's until Monday). A day already fetched can be run again at any time from its saved files.

## Turning it on and off

**Off until the repository variable `DAILY_RUN` is `on`** (Settings → Secrets and variables → Actions → Variables). Until then a push builds nothing, and a Run button's deploy creates no schedule (it keeps one that exists up to date). The Run button always works, so the first runs can be made by hand.

**Once on,** a push to `main` that changes a step's code builds the images, waits for a running edition to end, and updates the jobs, the workflow and the schedule; a Run button's deploy does too, and creates the schedule if it is missing. A push that changes only docs or tests does nothing.

**To stop the mornings,** setting `DAILY_RUN` back is not enough (it stops only the midday start): the schedule stays. Pause it:

```bash
gcloud scheduler jobs pause daily-run --location us-east4 --project rumi-ac215   # resume: ... resume
```

## The jobs

| Job | Image (folder) | Size | Time limit | Database |
|---|---|---|---|---|
| `ingest-papers` | `ingest_papers` | 1 CPU, 1 GiB | 45 min, retried once (14 min 26 s; 3 min with the downloads saved) | |
| `process-papers` | `process_papers` | 4 tasks of 4 CPU, 16 GiB | 90 min a task | |
| `process-papers --merge` | `process_papers` | 1 task of 4 CPU, 16 GiB | 15 min | |
| `index` | `index` | 2 CPU, 4 GiB | 120 min (22 min) | yes |
| `index --prune` | `index` | 2 CPU, 4 GiB | 10 min (3.5 min) | yes |
| `ingest-hn` | `ingest_hn` | 1 CPU, 1 GiB | 15 min, retried once (16 to 28 s) | |
| `load-posts` | `load_posts` | 1 CPU, 512 MiB | 10 min (12 to 22 s) | yes |

The times in brackets were measured on 12/03's edition (473 papers), the first whole one, when `process-papers` took 53 min as one task: 1 h 23 min in all, of which the comments took 1.5 min. Its first try, the evening before, failed when `index` ran out of its 45 minutes.

**12/08's edition had 1,099 papers,** against 428 the day before: `process-papers`, then one task with a 90-minute limit, was stopped at paper 721, and `index` (45 minutes then) would have needed about 42. Since then:
- `process-papers` runs as 4 tasks. From the measured time of each paper, the slowest of 4 shares takes about 20 minutes on 12/07's edition and about 40 on 12/08's, so 90 minutes a task fits an edition of twice that size. The same machine-minutes are paid, plus 3 more starts of about 2 minutes.
- `index` has 120 minutes.

The workflow waits for each step up to its limit for every attempt, plus 5 minutes to start.

Every job ([`jobs.py`](jobs.py)):
- runs as `rumi-daily-run`, which may only read and write the bucket, connect to `rumi-db`, read its password and call `embed`;
- has the bucket `gs://rumi-ac215-data` mounted at `/data`, laid out as `rumi_common/paths.py` says, as `./data` is in Compose;
- reads days as editions (`RUMI_DAY_KIND=edition`), and gets `RUMI_DAY` from each run, never from its settings;
- reaches the database as the live API does, if it needs it: the Cloud SQL socket, and the secret `rumi-db-password` as the file `/secrets/postgres_password`.

The workflow and the schedule run as `rumi-daily-workflow`, which may only run the jobs with a day, watch them, and start the workflow.

Settings that aren't in the repository: arXiv's contact address is the repository secret `ARXIV_CONTACT_EMAIL`. `EMBED_MODEL` and `EMBED_MODEL_REVISION` are repository variables, unset for the base model that `embed` serves.

## Adding a step

- **A source of comments:** one line in `SOURCES` ([`run.py`](run.py)) and one job in [`jobs.py`](jobs.py), named like its folder.
- **Any other step:** one `Step` in `STEPS`, in its group, and its job if it is new. A job with `tasks` runs that many at once, and Cloud Run tells each its number (`CLOUD_RUN_TASK_INDEX`, `CLOUD_RUN_TASK_COUNT`). A group in `CHAINED` skips its later steps after a failure.

## Four editions of passages in the database

The database ran on a machine with 0.6 GB of memory when this was measured (it is now `db-g1-small`), so after each load `index --prune` deletes the passages (chunks) of the items older than the newest 4 editions with papers, all but one per item: its vote passage, which a reader's 👍/👎 on it adds to their profile, so votes on older papers keep counting. Weekend editions have no papers, so on Monday the passages go back to Wednesday's. Everything else stays: the items, their item vectors (so an older item can still be related), figures, posts, and every file in the bucket, vectors included, so an older day can be loaded again without the GPU. Which reader does what with an older item: [`index`'s README](../index/README.md).

- It never runs after a failed paper step, refuses while an item is dated after today, and deletes nothing while fewer than 4 editions have papers.
- It runs `VACUUM (ANALYZE)` after deleting: in 12 simulated mornings left to autovacuum, autovacuum never ran and `chunks` doubled (2,061 MB, 371,444 dead rows). The table's indexes still grow about 5 MB a day (the vote passages left on old index pages keep them from emptying): years on the 10 GB disk. `REINDEX TABLE CONCURRENTLY chunks`, run by hand at a quiet time, gives the space back; one cancelled midway leaves `_ccnew` indexes to drop by hand.
- Its own time limit is 10 minutes (`PRUNE_MINUTES`, not `index`'s 120). Measured inside 600 MB and 1 CPU, editions of 45,000 passages, 12 mornings of load then prune: loads 5.0 to 7.5 s, prunes 1 to 5 s. Once the window was full, `chunks` grew from 944 to 1,014 MB on disk in 7 days, mostly its indexes; the vote passages themselves add about 4 MB an edition (1.5 GB a year).

The other deletes are `index` and `load_posts` replacing one source's day when it is run again; a test's files are replaced by the next test.

## Run and test

```bash
cd src/daily_run && uv run pytest --cov                     # tests
uv run python run.py --day 2026-12-03 --all --dry-run       # the steps, and what the workflow is given
uv run python run.py --day 2026-12-03 --dry-run             # what a start would resume (reads the records)
uv run python jobs.py --tag <commit> --dry-run              # the commands that create or update the jobs
uv run python run.py --deploy --schedule --dry-run          # the commands that update the workflow and the schedule
```
