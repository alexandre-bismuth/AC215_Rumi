"""The daily run's Cloud Run jobs: one per step, each from the image Compose builds for it.

    uv run python jobs.py --images                  # each job's image and folder, to build
    uv run python jobs.py --tag <commit>            # create or update every job
    uv run python jobs.py --tag <commit> --dry-run  # print the gcloud commands only

Run by .github/workflows/daily-run.yml as github-deploy, after it built and pushed the images
tagged <commit>. Every job:
- runs as rumi-daily-run, with no key file: it may only use the bucket, rumi-db and its
  password, and embed;
- has the bucket rumi-ac215-data mounted at /data, laid out as rumi_common/paths.py says;
- reaches rumi-db as the live API does, if it needs the database: the Cloud SQL socket, and the
  password from the secret rumi-db-password as the file the steps read;
- reads days as editions (RUMI_DAY_KIND=edition), and gets RUMI_DAY from each execution
  (run.py), never from here.
"""

import argparse
import os
import shlex
import subprocess
from dataclasses import dataclass, field

PROJECT = "rumi-ac215"
REGION = "us-east4"
REPO = f"{REGION}-docker.pkg.dev/{PROJECT}/rumi"
ACCOUNT = f"rumi-daily-run@{PROJECT}.iam.gserviceaccount.com"
BUCKET = "rumi-ac215-data"
DB = f"{PROJECT}:{REGION}:rumi-db"
DB_SECRET = "rumi-db-password"  # the Secret Manager secret's name (not its value), as in deploy-app
EMBED_URL = "https://embed-924630456969.us-east4.run.app"  # fixed: <service>-<project number>
# The steps' user in every image is uid 1000 (their Dockerfiles): the bucket's files are its own.
# implicit-dirs: a folder written by one job is seen by the next.
MOUNT_OPTIONS = "uid=1000;gid=1000;implicit-dirs"
# process-papers shares an edition between this many tasks, each on its own machine, then joins
# their parts (run.py). 12/08's 1,099 papers ran out of one machine's 90 minutes at paper 721;
# in 4 shares the slowest takes about 40 minutes (from each paper's own time), 20 on 12/07's 428.
PAPER_TASKS = 4


@dataclass
class Job:
    name: str  # the Cloud Run job, and its image in Artifact Registry
    folder: str  # its folder in src/, whose Dockerfile builds the image (as in Compose)
    cpu: str
    memory: str
    minutes: int  # how long one attempt of a task may take
    tasks: int = 1  # machines that share the work: Cloud Run tells each which one it is
    retries: int = 0  # attempts after a failure: only for steps that call other sites
    database: bool = False
    env: dict[str, str] = field(default_factory=dict)


def jobs(contact_email: str, embed_model: str, embed_revision: str) -> list[Job]:
    """Every job. process_papers converts PDFs one at a time with 4 threads. The paper steps'
    time limits are 2 to 3 times what the largest edition seen needs (12/08: 1,099 papers);
    the workflow waits for each step up to its limit for every attempt (run.py):
    - ingest-papers: 8.6 min for the 428 papers of 12/07, 21.6 min for 12/08's 1,099;
    - process-papers: on one machine, 67 min for 12/07 (9.4 s a paper) and 2 h 12 to 2 h 52
      expected for 12/08 (7.2 s a paper that day); in PAPER_TASKS shares, about 40 min for
      12/08's slowest;
    - index: 17 min for 12/07's 45,628 chunks, embedding on the GPU service; about 42 min
      expected for 12/08;
    - ingest-hn: one or two requests per day; load-posts: a few statements."""
    database_url = f"postgresql://rumi@/rumi?host=/cloudsql/{DB}"
    return [
        Job("ingest-papers", "ingest_papers", "1", "1Gi", 45, retries=1,
            env={"ARXIV_CONTACT_EMAIL": contact_email}),
        Job("process-papers", "process_papers", "4", "16Gi", 90, tasks=PAPER_TASKS),
        Job("index", "index", "2", "4Gi", 120, database=True,
            env={"DATABASE_URL": database_url, "EMBED_URL": EMBED_URL,
                 "EMBED_MODEL": embed_model, "EMBED_MODEL_REVISION": embed_revision}),
        Job("ingest-hn", "ingest_hn", "1", "1Gi", 15, retries=1),
        Job("load-posts", "load_posts", "1", "512Mi", 10, database=True,
            env={"DATABASE_URL": database_url}),
    ]  # fmt: skip


def deploy_command(job: Job, tag: str) -> list[str]:
    """gcloud's command that creates the job, or updates it to this image and these settings."""
    variables = {"RUMI_DAY_KIND": "edition", **job.env}  # every step reads days the same way
    env = ";".join(f"{key}={value}" for key, value in variables.items())
    command = [
        "gcloud", "run", "jobs", "deploy", job.name, "--project", PROJECT, "--region", REGION,
        "--image", f"{REPO}/{job.name}:{tag}", "--service-account", ACCOUNT,
        # --parallelism 0: no limit, so a job's tasks all run at the same time.
        "--tasks", str(job.tasks), "--parallelism", "0", "--max-retries", str(job.retries),
        "--task-timeout", f"{job.minutes}m",
        "--cpu", job.cpu, "--memory", job.memory,
        # Removed first, so an update replaces the mount instead of adding a second one.
        "--remove-volume", "data", "--remove-volume-mount", "/data",
        "--add-volume", f"name=data,type=cloud-storage,bucket={BUCKET},mount-options={MOUNT_OPTIONS}",
        "--add-volume-mount", "volume=data,mount-path=/data",
    ]  # fmt: skip
    # Replaces every variable. ^;^: values are separated by ";", so a value may hold a ",".
    command += ["--set-env-vars", f"^;^{env}"]
    if job.database:
        command += ["--set-cloudsql-instances", DB,
                    "--set-secrets", f"/secrets/postgres_password={DB_SECRET}:latest"]  # fmt: skip
    return command


def main() -> None:
    p = argparse.ArgumentParser(description="Create or update the daily run's Cloud Run jobs.")
    p.add_argument("--tag", help="the images' tag: the commit they were built from")
    p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
    p.add_argument("--images", action="store_true", help="print '<image> <folder>' per job")
    args = p.parse_args()
    if args.images:
        for job in jobs("", "", ""):
            print(f"{REPO}/{job.name} {job.folder}")
        return
    if not args.tag:
        p.error("--tag is required")
    # arXiv's contact address is a setting (a repository secret), never in the repository.
    # EMBED_MODEL and EMBED_MODEL_REVISION: the repository variables; empty means the base model,
    # which embed serves unless it was rebuilt with a fine-tuned one (src/embed/README.md).
    contact_email = os.environ.get("ARXIV_CONTACT_EMAIL", "")
    if not contact_email and not args.dry_run:
        raise SystemExit("Set ARXIV_CONTACT_EMAIL (arXiv asks for a contact address).")
    embed_model = os.environ.get("EMBED_MODEL", "")
    embed_revision = os.environ.get("EMBED_MODEL_REVISION", "")
    for job in jobs(contact_email, embed_model, embed_revision):
        command = deploy_command(job, args.tag)
        print(shlex.join(command).replace(contact_email or "\0", "***"), flush=True)
        if not args.dry_run:
            subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
