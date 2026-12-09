"""Tests for the weekly email's job and schedule (email_job.py): the commands, never run here."""

import email_job


def test_the_job_runs_the_sender_once_on_the_api_image():
    [job] = email_job.commands("abc1234", schedule=False, schedule_exists=False)
    assert job[:5] == ["gcloud", "run", "jobs", "deploy", "weekly-email"]
    assert f"{email_job.REPO}/api:abc1234" in job
    assert job[job.index("--args") + 1] == "weekly_email.py"
    assert job[job.index("--max-retries") + 1] == "0"  # the next run is the retry
    assert "RESEND_API_KEY=rumi-resend-api-key:latest" in job[job.index("--set-secrets") + 1]


def test_the_job_ranks_with_the_served_model(monkeypatch):
    # deploy-app.yml sets these from the Model Registry; unset, the base model.
    monkeypatch.delenv("EMBED_MODEL", raising=False)
    monkeypatch.delenv("EMBED_MODEL_REVISION", raising=False)
    [job] = email_job.commands("abc1234", schedule=False, schedule_exists=False)
    assert "EMBED_MODEL=;EMBED_MODEL_REVISION=;" in job[job.index("--set-env-vars") + 1]
    monkeypatch.setenv("EMBED_MODEL", "/app/embed/model")
    monkeypatch.setenv("EMBED_MODEL_REVISION", "20261126-022243-685d42f")
    [job] = email_job.commands("abc1234", schedule=False, schedule_exists=False)
    env = job[job.index("--set-env-vars") + 1]
    assert "EMBED_MODEL=/app/embed/model;EMBED_MODEL_REVISION=20261126-022243-685d42f;" in env


def test_the_schedule_starts_it_every_15_minutes_and_is_updated_once_made():
    _, create = email_job.commands("abc1234", schedule=True, schedule_exists=False)
    _, update = email_job.commands("abc1234", schedule=True, schedule_exists=True)
    assert create[3] == "create" and update[3] == "update"
    assert create[create.index("--schedule") + 1] == "*/15 * * * *"
    assert create[create.index("--uri") + 1].endswith("/jobs/weekly-email:run")


def test_dry_run_prints_the_commands(capsys):
    email_job.main(["--tag", "abc1234", "--schedule", "--dry-run"])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("gcloud run jobs deploy weekly-email")
    assert lines[1].startswith("gcloud scheduler jobs create http weekly-email")
