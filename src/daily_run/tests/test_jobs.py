"""The jobs' gcloud commands, checked without calling gcloud."""

import re
from datetime import date
from pathlib import Path

import jobs
import pytest
import run

EMAIL = "someone@example.edu"


def by_name() -> dict[str, list[str]]:
    return {j.name: jobs.deploy_command(j, "abc1234") for j in jobs.jobs(EMAIL, "", "")}


def flag(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def test_every_step_has_a_job_from_its_compose_image():
    assert list(by_name()) == ["ingest-papers", "process-papers", "index", "ingest-hn",
                               "load-posts"]  # fmt: skip
    command = by_name()["process-papers"]
    assert (
        flag(command, "--image") == "us-east4-docker.pkg.dev/rumi-ac215/rumi/process-papers:abc1234"
    )
    assert flag(command, "--service-account").startswith("rumi-daily-run@")


def test_every_job_mounts_the_bucket_at_data():
    for command in by_name().values():
        assert "bucket=rumi-ac215-data" in flag(command, "--add-volume")
        assert flag(command, "--add-volume-mount") == "volume=data,mount-path=/data"


def test_only_the_database_steps_reach_the_database():
    commands = by_name()
    for name in ["index", "load-posts"]:
        assert flag(commands[name], "--set-cloudsql-instances") == "rumi-ac215:us-east4:rumi-db"
        assert flag(commands[name], "--set-secrets").startswith("/secrets/postgres_password=")
        assert flag(commands[name], "--set-secrets").endswith(f"={jobs.DB_SECRET}:latest")
        assert "host=/cloudsql/rumi-ac215:us-east4:rumi-db" in flag(
            commands[name], "--set-env-vars"
        )
    for name in ["ingest-papers", "process-papers", "ingest-hn"]:
        assert "--set-secrets" not in commands[name]


def test_settings_reach_their_jobs():
    commands = by_name()
    assert flag(commands["ingest-papers"], "--set-env-vars").endswith(
        f";ARXIV_CONTACT_EMAIL={EMAIL}"
    )
    index_env = flag(commands["index"], "--set-env-vars")
    assert "EMBED_URL=https://embed-" in index_env and "EMBED_MODEL=;" in index_env
    for command in commands.values():  # every step reads days the same way
        assert flag(command, "--set-env-vars").startswith("^;^RUMI_DAY_KIND=edition")


def test_main_prints_the_commands_without_the_contact_address(monkeypatch, capsys):
    monkeypatch.setenv("ARXIV_CONTACT_EMAIL", EMAIL)
    monkeypatch.setattr("sys.argv", ["jobs.py", "--tag", "abc1234", "--dry-run"])
    jobs.main()
    out = capsys.readouterr().out
    assert out.count("gcloud run jobs deploy") == 5 and EMAIL not in out


def test_main_deploys_every_job(monkeypatch):
    ran = []
    monkeypatch.setenv("ARXIV_CONTACT_EMAIL", EMAIL)
    monkeypatch.setattr("sys.argv", ["jobs.py", "--tag", "abc1234"])
    monkeypatch.setattr(jobs.subprocess, "run", lambda c, check: ran.append(c[4]))
    jobs.main()
    assert len(ran) == 5


def test_main_needs_the_contact_address(monkeypatch):
    monkeypatch.delenv("ARXIV_CONTACT_EMAIL", raising=False)
    monkeypatch.setattr("sys.argv", ["jobs.py", "--tag", "abc1234"])
    with pytest.raises(SystemExit, match="ARXIV_CONTACT_EMAIL"):
        jobs.main()


def test_main_lists_the_images_to_build(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["jobs.py", "--images"])
    jobs.main()
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "us-east4-docker.pkg.dev/rumi-ac215/rumi/ingest-papers ingest_papers"
    assert lines[-1] == "us-east4-docker.pkg.dev/rumi-ac215/rumi/load-posts load_posts"


def test_a_whole_run_fits_in_the_workflow_s_time_limit():
    """If every step used its whole limit, with its retries, plus a minute to start each, the
    runner would still be alive to run the posts."""
    jobs_by_name = {j.name: j for j in jobs.jobs(EMAIL, "", "")}

    def limit(command: list[str]) -> int:  # an execution's own --task-timeout, else its job's
        job = jobs_by_name[command[4]]
        own = command[command.index("--task-timeout") + 1] if "--task-timeout" in command else ""
        return (int(own.removesuffix("m")) if own else job.minutes) * (1 + job.retries)

    worst = sum(limit(command) + 1 for _, command in run.plan(date(2026, 12, 3), "all"))
    workflow = (Path(__file__).parents[3] / ".github/workflows/daily-run.yml").read_text()
    runner = int(re.search(r"\n  run:\n(?:.*\n)*?    timeout-minutes: (\d+)", workflow).group(1))
    assert worst <= runner <= 360  # 360: GitHub's own limit for a job
