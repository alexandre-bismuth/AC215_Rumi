"""Runs one edition's jobs in order, each waiting for the one before:

    papers: ingest-papers -> process-papers -> index
    posts:  every source, for the edition and again for the edition before (points are young
            when first read) -> load-posts for both -> retention

    uv run python run.py --day 2026-12-03                 # every step
    uv run python run.py --day 2026-12-03 --steps posts   # only the posts and retention
    uv run python run.py --day 2026-12-03 --dry-run       # print the commands only

Papers never wait on posts: a failing paper step skips the paper steps after it, a failing source
skips nothing, and the run fails at the end, once everything else ran.
"""

import argparse
import shlex
import subprocess
import sys
from collections.abc import Callable
from datetime import date, timedelta

from jobs import PROJECT, REGION

PAPER_STEPS = ["ingest-papers", "process-papers", "index"]
# The sources of posts: one line per source, plus its job in jobs.py.
SOURCES = ["ingest-hn"]


def execute_command(job: str, day: date, args: list[str] | None = None) -> list[str]:
    """gcloud's command that runs the job for one edition and waits until it ends."""
    command = ["gcloud", "run", "jobs", "execute", job, "--project", PROJECT, "--region", REGION,
               "--wait", "--update-env-vars", f"RUMI_DAY={day.isoformat()}"]  # fmt: skip
    if args:  # replaces the image's command, so it names the program too
        command += ["--args", ",".join(["python", "main.py", *args])]
    return command


def plan(day: date, steps: str) -> list[tuple[str, list[str]]]:
    """The commands to run, in order, each with its group: "papers" or "posts"."""
    papers = [("papers", execute_command(job, day)) for job in PAPER_STEPS]
    before = day - timedelta(days=1)
    posts = [("posts", execute_command(source, day)) for source in SOURCES]
    posts += [("posts", execute_command(source, before, ["--refresh"])) for source in SOURCES]
    posts += [("posts", execute_command("load-posts", before)),
              ("posts", execute_command("load-posts", day)),
              ("posts", execute_command("retention", day))]  # fmt: skip
    return {"all": papers + posts, "papers": papers, "posts": posts}[steps]


def run(day: date, steps: str, execute: Callable[[list[str]], int]) -> list[str]:
    """Run the plan; returns the commands that failed or were skipped."""
    failed = []
    papers_failed = False
    for group, command in plan(day, steps):
        print(f"::group::{shlex.join(command)}", flush=True)  # folded in GitHub's log
        if group == "papers" and papers_failed:
            print("skipped: an earlier paper step failed", flush=True)
            ok = False
        else:
            ok = execute(command) == 0
        print("::endgroup::", flush=True)
        if not ok:
            failed.append(shlex.join(command))
            papers_failed = papers_failed or group == "papers"
    return failed


def main() -> None:
    p = argparse.ArgumentParser(description="Run one edition's Cloud Run jobs in order.")
    p.add_argument("--day", required=True, type=date.fromisoformat, help="the edition, YYYY-MM-DD")
    p.add_argument("--steps", choices=["all", "papers", "posts"], default="all")
    p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    args = p.parse_args()

    def execute(command: list[str]) -> int:
        return 0 if args.dry_run else subprocess.run(command, check=False).returncode

    failed = run(args.day, args.steps, execute)
    if failed:
        sys.exit("Failed or skipped:\n" + "\n".join(failed))


if __name__ == "__main__":
    main()
