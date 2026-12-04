"""Runs one edition's jobs in order, each waiting for the one before:

    papers: ingest-papers -> process-papers -> index -> index --prune (the chunks of editions
            older than the newest 4 with papers are deleted; the bucket keeps everything)
    posts:  every source, for the edition and again for the edition before (points are young
            when first read) -> load-posts for both

    uv run python run.py --day 2026-12-03                       # every step
    uv run python run.py --day 2026-12-03 --steps posts         # only the posts
    uv run python run.py --day 2026-12-03 --max-papers 5        # a test: 5 papers, no database
    uv run python run.py --scheduled                            # what the schedule runs
    uv run python run.py --day 2026-12-03 --dry-run             # print the commands only

Papers never wait on posts: a failing paper step skips the paper steps after it (so nothing is
deleted after a failed load), a failing source skips nothing, and the run fails at the end, once
everything else ran.

--scheduled is today's edition (Eastern), and it may be started several times a morning
(daily-run.yml): before RUN_TIME it does nothing, and after, it runs only the groups whose last
job hasn't yet succeeded for today. So a later start recovers a missed or failed morning.
"""

import argparse
import json
import shlex
import subprocess
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta

from jobs import PROJECT, REGION
from rumi_common.days import EASTERN, RUN_TIME

PAPER_STEPS = ["ingest-papers", "process-papers", "index"]
# The sources of posts: one line per source, plus its job in jobs.py.
SOURCES = ["ingest-hn"]
# Each group is done once its last job has succeeded for the day.
LAST_JOB = {"papers": "index", "posts": "load-posts"}
# index --prune's own time limit, shorter than index's: a delete took 1 to 5 s at 4 editions,
# inside the database's 0.6 GB; most of it is the image starting.
PRUNE_MINUTES = 10


def execute_command(job: str, day: date, args: list[str] | None = None,
                    env: dict[str, str] | None = None, minutes: int | None = None) -> list[str]:  # fmt: skip
    """gcloud's command that runs the job for one edition and waits until it ends; `minutes`
    replaces the job's time limit for this execution."""
    env_vars = ",".join(f"{k}={v}" for k, v in {"RUMI_DAY": day.isoformat(), **(env or {})}.items())
    command = ["gcloud", "run", "jobs", "execute", job, "--project", PROJECT, "--region", REGION,
               "--wait", "--update-env-vars", env_vars]  # fmt: skip
    if args:  # replaces the image's command, so it names the program too
        command += ["--args", ",".join(["python", "main.py", *args])]
    if minutes:
        command += ["--task-timeout", f"{minutes}m"]
    return command


def plan(day: date, steps: str, max_papers: int | None = None) -> list[tuple[str, list[str]]]:
    """The commands to run, in order, each with its group: "papers" or "posts".

    With max_papers, a test: ingest-papers keeps that many papers, and the run stops before
    index, so a cut edition never reaches the database or counts as done.
    """
    if max_papers:
        cap = {"RUMI_MAX_PAPERS": str(max_papers)}
        return [("papers", execute_command("ingest-papers", day, env=cap)),
                ("papers", execute_command("process-papers", day))]  # fmt: skip
    papers = [("papers", execute_command(job, day)) for job in PAPER_STEPS]
    papers += [("papers", execute_command("index", day, ["--prune"], minutes=PRUNE_MINUTES))]
    before = day - timedelta(days=1)
    posts = [("posts", execute_command(source, day)) for source in SOURCES]
    posts += [("posts", execute_command(source, before, ["--refresh"])) for source in SOURCES]
    posts += [("posts", execute_command("load-posts", before)),
              ("posts", execute_command("load-posts", day))]  # fmt: skip
    return {"all": papers + posts, "papers": papers, "posts": posts}[steps]


def run(day: date, steps: str, execute: Callable[[list[str]], int],
        max_papers: int | None = None) -> list[str]:  # fmt: skip
    """Run the plan; returns the commands that failed or were skipped."""
    failed = []
    papers_failed = False
    for group, command in plan(day, steps, max_papers):
        print(f"::group::{shlex.join(command)}", flush=True)  # folded in GitHub's log
        if group == "papers" and papers_failed:
            print("skipped: a paper step failed", flush=True)
            ok = False
        else:
            ok = execute(command) == 0
        print("::endgroup::", flush=True)
        if not ok:
            failed.append(shlex.join(command))
            papers_failed = papers_failed or group == "papers"
    return failed


def succeeded(job: str, day: date, executions: list[dict]) -> bool:
    """Whether one of the job's executions ran for this day (its RUMI_DAY) and succeeded."""
    for execution in executions:
        containers = execution.get("spec", {}).get("template", {}).get("spec", {})
        env = {var.get("name"): var.get("value") for container in containers.get("containers", [])
               for var in container.get("env", [])}  # fmt: skip
        if env.get("RUMI_DAY") == day.isoformat() and execution.get("status", {}).get(
            "succeededCount", 0
        ):
            return True
    return False


def list_executions(job: str) -> list[dict]:
    """The job's latest executions, as gcloud gives them. None yet (or no job): an empty list."""
    result = subprocess.run(
        ["gcloud", "run", "jobs", "executions", "list", "--job", job, "--project", PROJECT,
         "--region", REGION, "--limit", "20", "--format", "json"],
        capture_output=True, text=True, check=False,
    )  # fmt: skip
    return json.loads(result.stdout or "[]") if result.returncode == 0 else []


def scheduled_steps(now: datetime, executions: Callable[[str], list[dict]]) -> str | None:
    """What a scheduled start should run for today's edition: "all", "papers", "posts", or
    None (too early, or already done)."""
    day = now.date()
    if now.time() < RUN_TIME:
        return None
    todo = [group for group, job in LAST_JOB.items() if not succeeded(job, day, executions(job))]
    return {("papers", "posts"): "all", ("papers",): "papers", ("posts",): "posts"}.get(tuple(todo))


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Run one edition's Cloud Run jobs in order.")
    p.add_argument("--day", type=date.fromisoformat, help="the edition, YYYY-MM-DD")
    p.add_argument("--steps", choices=["all", "papers", "posts"], default="all")
    p.add_argument("--max-papers", type=int, help="a test: this many papers, no database")
    p.add_argument("--scheduled", action="store_true", help="today's edition, what isn't done")
    p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    args = p.parse_args(argv)

    def execute(command: list[str]) -> int:
        return 0 if args.dry_run else subprocess.run(command, check=False).returncode

    day, steps = args.day, args.steps
    if args.scheduled:
        now = datetime.now(EASTERN)
        day, steps = now.date(), scheduled_steps(now, list_executions)
        if steps is None:
            print(f"Nothing to do at {now:%H:%M} Eastern for {day}: before {RUN_TIME:%H:%M}, "
                  "or already done", flush=True)  # fmt: skip
            return
    elif day is None:
        p.error("--day is required unless --scheduled")
    print(f"Edition {day}, steps: {steps}", flush=True)
    failed = run(day, steps, execute, args.max_papers)
    if failed:
        sys.exit("Failed or skipped:\n" + "\n".join(failed))


if __name__ == "__main__":
    main()
