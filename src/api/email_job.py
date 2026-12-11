"""The weekly email's Cloud Run job and its schedule: weekly_email.py sends, this says where and when.

    python3 email_job.py --tag <commit>             # create or update the job on that api image
    python3 email_job.py --tag <commit> --schedule  # and create or update its schedule
    python3 email_job.py --tag <commit> --dry-run   # print the gcloud commands only

Standard library only, so a deploy can run it without the api's packages. The job runs on the
api's image, so it sends with the code the site runs. It:
- runs as rumi-weekly-email, which may only reach rumi-db, read its password and Resend's key,
  and call embed (only if a reader's profile vector is missing);
- reaches rumi-db as the api does: the Cloud SQL socket, the password as the file search.py reads;
- tries once: the next run, 15 minutes later, is the retry.
"""

import argparse
import os
import shlex
import subprocess

PROJECT = "rumi-ac215"
REGION = "us-east4"
REPO = f"{REGION}-docker.pkg.dev/{PROJECT}/rumi"
JOB = "weekly-email"  # the Cloud Run job, and the schedule that starts it
ACCOUNT = f"rumi-weekly-email@{PROJECT}.iam.gserviceaccount.com"
DB = f"{PROJECT}:{REGION}:rumi-db"
# Secret Manager secrets, by name (never their values), as in deploy-app.yml and daily_run/jobs.py.
DB_SECRET = "rumi-db-password"  # the database's password, mounted as the file search.py reads
KEY_SECRET = "rumi-resend-api-key"  # Resend's key, as RESEND_API_KEY
SECRETS = f"/secrets/postgres_password={DB_SECRET}:latest,RESEND_API_KEY={KEY_SECRET}:latest"
# Where the email's links point, as the api's APP_URL (deploy-app.yml) until getrumi.me serves it.
APP_URL = "https://frontend-924630456969.us-east4.run.app"
EMBED_URL = "https://embed-924630456969.us-east4.run.app"
# Every 15 minutes, every day: readers pick their day, and their time on the hour or the half hour
# in their zone; a few zones are 15 or 45 minutes off the hour (Nepal, Chatham).
SCHEDULE = "*/15 * * * *"
# One attempt's limit: 50 readers (weekly_email.PER_RUN) at ~1 s each, with room for embed waking.
MINUTES = 10


def commands(tag: str, schedule: bool, schedule_exists: bool) -> list[list[str]]:
    """gcloud's commands: the job on this image, then (schedule) its schedule."""
    where = ["--project", PROJECT, "--region", REGION]
    # The served embedding model, as deploy-app.yml gives the api (empty: the base model): the
    # email ranks with the same vectors as the site.
    model = os.environ.get("EMBED_MODEL", "")
    revision = os.environ.get("EMBED_MODEL_REVISION", "")
    env = (f"SEARCH_MODE=live;APP_URL={APP_URL};EMBED_URL={EMBED_URL};"
           f"EMBED_MODEL={model};EMBED_MODEL_REVISION={revision};"
           f"DATABASE_URL=postgresql://rumi@/rumi?host=/cloudsql/{DB}")  # fmt: skip
    result = [[
        "gcloud", "run", "jobs", "deploy", JOB, *where, "--image", f"{REPO}/api:{tag}",
        "--command", "python", "--args", "weekly_email.py", "--service-account", ACCOUNT,
        "--tasks", "1", "--max-retries", "0", "--task-timeout", f"{MINUTES}m",
        "--cpu", "1", "--memory", "1Gi", "--set-cloudsql-instances", DB,
        "--set-secrets", SECRETS, "--set-env-vars", f"^;^{env}",
    ]]  # fmt: skip
    if schedule:
        run_url = f"https://run.googleapis.com/v2/projects/{PROJECT}/locations/{REGION}/jobs/{JOB}"
        result.append([
            "gcloud", "scheduler", "jobs", "update" if schedule_exists else "create", "http", JOB,
            "--project", PROJECT, "--location", REGION, "--schedule", SCHEDULE, "--time-zone", "UTC",
            "--uri", f"{run_url}:run", "--http-method", "POST", "--oauth-service-account-email", ACCOUNT,
        ])  # fmt: skip
    return result


def schedule_exists() -> bool:
    command = ["gcloud", "scheduler", "jobs", "describe", JOB, "--project", PROJECT,
               "--location", REGION]  # fmt: skip
    return subprocess.run(command, capture_output=True, check=False).returncode == 0


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Create or update the weekly email's job and schedule.")
    p.add_argument("--tag", required=True, help="the api image's tag: the commit it was built from")
    p.add_argument("--schedule", action="store_true", help="also create or update the schedule")
    p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    args = p.parse_args(argv)
    exists = args.schedule and not args.dry_run and schedule_exists()
    for command in commands(args.tag, args.schedule, exists):
        print(shlex.join(command), flush=True)
        if not args.dry_run:
            subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
