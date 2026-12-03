"""The order of a run, with gcloud replaced by a fake that records each command."""

from datetime import date

import pytest
import run

DAY = date(2026, 12, 3)


class FakeGcloud:
    """Answers each command with 0, or 1 for the jobs in `failing`."""

    def __init__(self, failing: tuple[str, ...] = ()) -> None:
        self.failing, self.ran = failing, []

    def __call__(self, command: list[str]) -> int:
        job, day = command[4], command[command.index("--update-env-vars") + 1]
        self.ran.append((job, day.removeprefix("RUMI_DAY="), "--args" in command))
        return 1 if job in self.failing else 0


def test_a_run_goes_papers_then_sources_then_posts_then_retention():
    gcloud = FakeGcloud()
    assert run.run(DAY, "all", gcloud) == []
    assert gcloud.ran == [
        ("ingest-papers", "2026-12-03", False),
        ("process-papers", "2026-12-03", False),
        ("index", "2026-12-03", False),
        ("ingest-hn", "2026-12-03", False),
        ("ingest-hn", "2026-12-02", True),  # the edition before, read again: --refresh
        ("load-posts", "2026-12-02", False),
        ("load-posts", "2026-12-03", False),
        ("retention", "2026-12-03", False),
    ]


def test_a_failing_source_stops_nothing_and_fails_the_run_at_the_end():
    gcloud = FakeGcloud(failing=("ingest-hn",))
    failed = run.run(DAY, "all", gcloud)
    assert len(gcloud.ran) == 8  # every step ran
    assert len(failed) == 2 and all("ingest-hn" in f for f in failed)


def test_a_failing_paper_step_skips_the_paper_steps_after_it_but_not_the_posts():
    gcloud = FakeGcloud(failing=("ingest-papers",))
    failed = run.run(DAY, "all", gcloud)
    assert [job for job, _, _ in gcloud.ran] == [
        "ingest-papers", "ingest-hn", "ingest-hn", "load-posts", "load-posts", "retention"
    ]  # fmt: skip
    assert [f.split()[4] for f in failed] == ["ingest-papers", "process-papers", "index"]


def test_steps_pick_the_papers_or_the_posts():
    assert [c[4] for _, c in run.plan(DAY, "papers")] == run.PAPER_STEPS
    assert next(c[4] for _, c in run.plan(DAY, "posts")) == "ingest-hn"


def test_each_job_runs_for_the_edition_and_waits():
    command = run.execute_command("ingest-hn", DAY, ["--refresh"])
    assert command[:5] == ["gcloud", "run", "jobs", "execute", "ingest-hn"]
    assert "--wait" in command
    assert command[-4:] == ["--update-env-vars", "RUMI_DAY=2026-12-03",
                            "--args", "python,main.py,--refresh"]  # fmt: skip


def test_main_fails_when_a_step_fails(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["run.py", "--day", "2026-12-03", "--steps", "posts"])
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: type("R", (), {"returncode": 1})())
    with pytest.raises(SystemExit, match="Failed or skipped"):
        run.main()


def test_main_dry_run_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["run.py", "--day", "2026-12-03", "--dry-run"])
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: pytest.fail("ran a command"))
    run.main()
    assert capsys.readouterr().out.count("gcloud run jobs execute") == 8
