"""The daily run's one definition: its steps, in order, their groups and their settings.
Cloud Scheduler starts it each morning; the Cloud Workflow in workflow.yaml carries the steps out.

    papers:   ingest-papers -> process-papers (4 tasks, each a share of the papers) ->
              process-papers --merge (their parts joined) -> index -> index --prune (the chunks
              of editions older than the newest 4 with papers are deleted; the bucket keeps
              everything)
    comments: every source, for the edition and again for the edition before (points are young
              when first read) -> load-posts for both

    uv run python run.py --day 2026-12-03 --dry-run       # what a start would run, and why
    uv run python run.py --day 2026-12-03                 # start what the edition still needs
    uv run python run.py --day 2026-12-03 --all           # start every step, even those done
    uv run python run.py --day 2026-12-03 --max-papers 5  # a test: 5 papers, no database
    uv run python run.py --midday                         # the midday start (see MIDDAY)
    uv run python run.py --deploy [--schedule]            # update the workflow (and the schedule)

A start returns at once: the workflow runs for an hour or two in GCP, and a failure raises an
alert (src/monitoring). Started by hand, the run resumes at the first step the edition hasn't
finished (`unfinished`), read from the jobs' own execution records. A failed paper step skips
the paper steps after it, so nothing is pruned after a failed load.
"""

import argparse
import json
import shlex
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from jobs import PAPER_TASKS, PROJECT, REGION, jobs
from rumi_common.days import EASTERN, RUN_TIME

WORKFLOW = "daily-run"  # the workflow, and the schedule that starts it
# The workflow and the schedule run as this account: it may run the jobs with a day, watch them,
# and start the workflow (the script in the PR that added it).
ACCOUNT = f"rumi-daily-workflow@{PROJECT}.iam.gserviceaccount.com"
# 8:03 Eastern: 3 minutes after the edition's window closes, so its last posts are in, and off
# the busy top of the hour. Scheduler reads the time zone, so one start fits winter and summer.
START = (datetime.combine(date.min, RUN_TIME) + timedelta(minutes=3)).time()
# How long the workflow waits for an execution: its time limit for each attempt, plus this for
# it to start (an image pull and the bucket mount: under 10 s in 12/03's executions).
START_MINUTES = 5
# index --prune's own time limit, shorter than index's: a delete took 1 to 5 s at 4 editions,
# inside the database's 0.6 GB; most of it is the image starting.
PRUNE_MINUTES = 10
# process-papers --merge's own time limit: it reads the tasks' parts and writes them as two
# files. 19 s on a laptop for 4 parts the size of 12/08's edition (110,876 chunks, 0.9 GB of
# memory), most of it Python starting; the rest is for the image and the bucket.
MERGE_MINUTES = 15
# The midday start (daily-run.yml's schedule) starts nothing before noon Eastern: GitHub can run a
# schedule hours late, and on 12/12 the 12:03 pm start of 12/11 ran at 3:37 am, so it started the
# 12/12 edition before its morning start. Nor while an edition runs, so two never overlap.
MIDDAY = time(12)


@dataclass(frozen=True)
class Step:
    group: str
    job: str
    args: tuple[str, ...] = ()  # main.py's arguments
    days_before: int = 0  # 1: the edition before
    minutes: int | None = None  # this step's own time limit, else its job's
    tasks: int | None = None  # how many tasks it runs, else its job's


# Each step reads what the steps before it wrote, so it runs after them. In a chained group a
# failed step skips the group's later steps; the other groups run anyway.
CHAINED = {"papers"}
SOURCES = ["ingest-hn"]  # the sources of comments: one line each, plus its job in jobs.py
STEPS = [
    Step("papers", "ingest-papers"),
    Step("papers", "process-papers"),
    Step("papers", "process-papers", ("--merge", str(PAPER_TASKS)), minutes=MERGE_MINUTES, tasks=1),
    Step("papers", "index"),
    Step("papers", "index", ("--prune",), minutes=PRUNE_MINUTES),
    *(Step("comments", source) for source in SOURCES),
    *(Step("comments", source, ("--refresh",), days_before=1) for source in SOURCES),
    Step("comments", "load-posts", days_before=1),
    Step("comments", "load-posts"),
]
TEST_STEPS = STEPS[:3]  # --max-papers: the cut edition never reaches the database
# A test's files: its own folder of the bucket, so it never replaces an edition's (a 1-paper
# test of 12/03 replaced its converted papers). Empty, so it lists from arXiv's live feed:
# today's edition only.
TEST_DATA_DIR = "/data/test"


def name(step: Step) -> str:
    before = " (the edition before)" if step.days_before else ""
    return " ".join([step.job, *step.args]) + before


def container_args(step: Step) -> tuple[str, ...]:
    """The execution's arguments: they replace the image's command, so they name the program."""
    return ("python", "main.py", *step.args) if step.args else ()


def argument(day: date | None, steps: list[Step], max_papers: int | None = None) -> dict:
    """What the workflow is given: the day (none: today, Eastern) and each step's settings."""
    limits = {job.name: job for job in jobs("", "", "")}
    test = [{"name": "RUMI_MAX_PAPERS", "value": str(max_papers)},
            {"name": "RUMI_DATA_DIR", "value": TEST_DATA_DIR}] if max_papers else []  # fmt: skip
    entries = []
    for step in steps:
        job = limits[step.job]
        seconds = (step.minutes or job.minutes) * 60
        entries.append({
            "name": name(step), "group": step.group, "chained": step.group in CHAINED,
            "job": step.job, "days_before": step.days_before,
            "args": list(container_args(step)), "tasks": step.tasks or job.tasks,
            # Every step of a test carries the cap (it never counts as done) and its folder.
            "env": test, "timeout": f"{seconds}s",
            "wait": seconds * (1 + job.retries) + START_MINUTES * 60,
        })  # fmt: skip
    day_field = {"day": day.isoformat()} if day else {}
    return {"time_zone": EASTERN.key, **day_field, "steps": entries}


@dataclass(frozen=True)
class Execution:
    """One execution of a job, as its record shows it."""

    job: str
    day: str | None  # its RUMI_DAY
    args: tuple[str, ...]
    succeeded: bool
    test: bool  # a capped run (--max-papers): never counts, either way
    created: datetime
    ended: datetime | None


def execution(record: dict) -> Execution:
    """From `gcloud run jobs executions list --format json`: an execution keeps the overrides it
    was started with (RUMI_DAY, the arguments) in its template, as the runs of 12/03 show.
    It succeeded when every one of its tasks did (a record without a count has one task)."""
    container = record["spec"]["template"]["spec"]["containers"][0]
    env = {var["name"]: var.get("value") for var in container.get("env", [])}
    status = record.get("status", {})
    ended = status.get("completionTime")
    return Execution(
        job=record["metadata"]["labels"]["run.googleapis.com/job"],
        day=env.get("RUMI_DAY"),
        args=tuple(container.get("args") or ()),
        succeeded=status.get("succeededCount", 0) == record["spec"].get("taskCount", 1),
        test="RUMI_MAX_PAPERS" in env,
        created=datetime.fromisoformat(record["metadata"]["creationTimestamp"]),
        ended=datetime.fromisoformat(ended) if ended else None,
    )


def unfinished(day: date, steps: list[Step], executions: list[Execution]) -> list[Step]:
    """The steps from the first one the edition hasn't finished. A step is finished when its
    latest execution for its day and arguments succeeded, and started after the step before it
    ended: a step that ran before what it reads was rewritten runs again. So a failed `index`
    resumes at `index`, and comments loaded before it (linked to no paper) are loaded again; and
    the comments are done only when every source and `load-posts` succeeded, in that order.
    Tests are left out: they write in their own folder, so the edition's files are as it left them."""
    executions = [e for e in executions if not e.test]
    after = None
    for i, step in enumerate(steps):
        day_of = (day - timedelta(days=step.days_before)).isoformat()
        key = (step.job, day_of, container_args(step))
        mine = [e for e in executions if (e.job, e.day, e.args) == key]
        latest = max(mine, key=lambda e: e.created, default=None)
        if not latest or not latest.succeeded or (after and latest.created < after):
            return steps[i:]
        after = latest.ended
    return []


def list_executions() -> list[Execution]:
    """Every job's executions (about 8 a day). A failure stops the start: without the records,
    the safe default would be the whole edition again, an hour of conversion."""
    command = ["gcloud", "run", "jobs", "executions", "list", "--project", PROJECT,
               "--region", REGION, "--format", "json"]  # fmt: skip
    result = subprocess.run(command, capture_output=True, text=True, check=True)
    return [execution(record) for record in json.loads(result.stdout or "[]")]


def now() -> datetime:
    return datetime.now(EASTERN)


def running() -> bool:
    """Whether an execution of the workflow is running."""
    command = ["gcloud", "workflows", "executions", "list", WORKFLOW, "--project", PROJECT,
               "--location", REGION, "--filter", "state=ACTIVE", "--format", "value(name)"]  # fmt: skip
    return bool(subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip())


def start_command(argument: dict) -> list[str]:
    """Starts one execution of the workflow and returns at once (`run` would wait)."""
    return ["gcloud", "workflows", "execute", WORKFLOW, "--project", PROJECT,
            "--location", REGION, "--data", json.dumps(argument)]  # fmt: skip


def deploy_commands(schedule: bool, exists: bool) -> list[list[str]]:
    """The workflow, then the schedule: each morning at START, Eastern time, it starts every step
    for that day's edition. A schedule that exists is always updated, so the steps in its message
    follow STEPS; it is created only when asked (`schedule`)."""
    where = ["--project", PROJECT, "--location", REGION]
    commands = [["gcloud", "workflows", "deploy", WORKFLOW, *where,
                 "--source", str(Path(__file__).with_name("workflow.yaml")),
                 "--service-account", ACCOUNT]]  # fmt: skip
    if schedule or exists:
        url = f"https://workflowexecutions.googleapis.com/v1/projects/{PROJECT}/locations/{REGION}/workflows/{WORKFLOW}/executions"
        body = {"argument": json.dumps(argument(None, STEPS))}  # no day: today's, Eastern
        commands.append([
            "gcloud", "scheduler", "jobs", "update" if exists else "create", "http", WORKFLOW,
            *where, "--schedule", f"{START.minute} {START.hour} * * *", "--time-zone", EASTERN.key,
            "--uri", url, "--http-method", "POST", "--message-body", json.dumps(body),
            "--oauth-service-account-email", ACCOUNT,
        ])  # fmt: skip
    return commands


def schedule_exists() -> bool:
    command = ["gcloud", "scheduler", "jobs", "describe", WORKFLOW, "--project", PROJECT,
               "--location", REGION]  # fmt: skip
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode and "NOT_FOUND" not in result.stderr:  # not an absent schedule
        raise SystemExit(result.stderr)
    return result.returncode == 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Start one edition of the daily run in GCP.")
    p.add_argument("--day", type=date.fromisoformat, help="the edition (default: today, Eastern)")
    p.add_argument("--all", action="store_true", help="every step, even those already done")
    p.add_argument("--max-papers", type=int, help="a test: this many papers, no database")
    p.add_argument(
        "--midday",
        action="store_true",
        help="the midday start: nothing before noon Eastern or while an edition runs",
    )
    p.add_argument("--dry-run", action="store_true", help="print what would run, start nothing")
    p.add_argument("--deploy", action="store_true", help="update the workflow")
    p.add_argument("--schedule", action="store_true", help="with --deploy: create the schedule")
    args = p.parse_args(argv)
    if args.max_papers is not None and args.max_papers < 1:
        p.error("--max-papers must be at least 1")

    if args.deploy:
        exists = schedule_exists()
        for command in deploy_commands(args.schedule, exists):
            print(shlex.join(command), flush=True)
            if not args.dry_run:
                subprocess.run(command, check=True)
        return

    if args.midday:
        if now().time() < MIDDAY:
            print(f"Midday start at {now():%H:%M} Eastern, before noon: nothing started")
            return
        if running():
            print("An edition is running: nothing started")
            return

    day = args.day or now().date()
    if args.max_papers:
        steps = TEST_STEPS
    elif args.all:
        steps = STEPS
    else:
        steps = unfinished(day, STEPS, list_executions())
    print(f"Edition {day}: " + ("nothing left to run" if not steps else "runs"), flush=True)
    for step in steps:
        print(f"  {step.group}: {name(step)}")
    if not steps:
        return
    command = start_command(argument(day, steps, args.max_papers))
    print(shlex.join(command), flush=True)
    if not args.dry_run:
        sys.exit(subprocess.run(command, check=False).returncode)


if __name__ == "__main__":
    main()
