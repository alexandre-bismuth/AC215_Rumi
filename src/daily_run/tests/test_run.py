"""The order of a run, with gcloud replaced by a fake that records each command."""

from datetime import date, datetime

import pytest
import run
from rumi_common.days import EASTERN

DAY = date(2026, 12, 3)


class FakeGcloud:
    """Answers each command with 0, or 1 for the jobs in `failing`."""

    def __init__(self, failing: tuple[str, ...] = ()) -> None:
        self.failing, self.ran = failing, []

    def __call__(self, command: list[str]) -> int:
        job, env = command[4], command[command.index("--update-env-vars") + 1]
        self.ran.append((job, env.split(",")[0].removeprefix("RUMI_DAY="), "--args" in command))
        return 1 if job in self.failing else 0


def test_a_run_goes_papers_then_sources_then_posts():
    gcloud = FakeGcloud()
    assert run.run(DAY, "all", gcloud) == []
    assert gcloud.ran == [
        ("ingest-papers", "2026-12-03", False),
        ("process-papers", "2026-12-03", False),
        ("index", "2026-12-03", False),
        ("index", "2026-12-03", True),  # --prune, once the edition is loaded
        ("ingest-hn", "2026-12-03", False),
        ("ingest-hn", "2026-12-02", True),  # the edition before, read again: --refresh
        ("load-posts", "2026-12-02", False),
        ("load-posts", "2026-12-03", False),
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
        "ingest-papers", "ingest-hn", "ingest-hn", "load-posts", "load-posts"
    ]  # fmt: skip
    # Nothing is deleted after a failed load: --prune is skipped with the rest.
    assert [f.split()[4] for f in failed] == ["ingest-papers", "process-papers", "index", "index"]


def test_steps_pick_the_papers_or_the_posts():
    assert [c[4] for _, c in run.plan(DAY, "papers")] == [*run.PAPER_STEPS, "index"]
    assert next(c[4] for _, c in run.plan(DAY, "posts")) == "ingest-hn"


def test_each_job_runs_for_the_edition_and_waits():
    command = run.execute_command("ingest-hn", DAY, ["--refresh"])
    assert command[:5] == ["gcloud", "run", "jobs", "execute", "ingest-hn"]
    assert "--wait" in command
    assert command[-4:] == ["--update-env-vars", "RUMI_DAY=2026-12-03",
                            "--args", "python,main.py,--refresh"]  # fmt: skip
    capped = run.execute_command("ingest-papers", DAY, env={"RUMI_MAX_PAPERS": "5"})
    assert capped[-1] == "RUMI_DAY=2026-12-03,RUMI_MAX_PAPERS=5"


def test_main_fails_when_a_step_fails(monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: type("R", (), {"returncode": 1})())
    with pytest.raises(SystemExit, match="Failed or skipped"):
        run.main(["--day", "2026-12-03", "--steps", "posts"])


def test_main_dry_run_runs_nothing(monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: pytest.fail("ran a command"))
    run.main(["--day", "2026-12-03", "--dry-run"])
    assert capsys.readouterr().out.count("gcloud run jobs execute") == 8


def test_a_test_run_stops_before_the_database():
    commands = [c for _, c in run.plan(DAY, "all", max_papers=5)]
    assert [c[4] for c in commands] == ["ingest-papers", "process-papers"]
    assert commands[0][-1] == "RUMI_DAY=2026-12-03,RUMI_MAX_PAPERS=5"


def execution(day: str, succeeded: int) -> dict:
    """An execution as `gcloud run jobs executions list --format json` gives it (abridged)."""
    env = [{"name": "RUMI_DAY_KIND", "value": "edition"}, {"name": "RUMI_DAY", "value": day}]
    return {"spec": {"template": {"spec": {"containers": [{"env": env}]}}},
            "status": {"succeededCount": succeeded}}  # fmt: skip


def test_a_job_has_succeeded_for_a_day_only_with_that_day_and_a_success():
    assert run.succeeded("index", DAY, [execution("2026-12-03", 1)])
    assert not run.succeeded("index", DAY, [execution("2026-12-03", 0)])  # failed
    assert not run.succeeded("index", DAY, [execution("2026-12-02", 1)])  # another day
    assert not run.succeeded("index", DAY, [{}])  # nothing readable: run again


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 3, hour, minute, tzinfo=EASTERN)


@pytest.mark.parametrize(
    ("now", "done", "steps"),
    [
        (at(7, 3), set(), None),  # winter's first start: before 8:00, nothing
        (at(8, 3), set(), "all"),
        (at(10, 3), {"index"}, "posts"),  # the papers ran at 8:03, the posts failed
        (at(10, 3), {"load-posts"}, "papers"),  # the papers failed, the posts ran
        (at(10, 3), {"index", "load-posts"}, None),  # all done: a later start does nothing
    ],
)
def test_a_scheduled_start_runs_only_what_today_still_needs(now, done, steps):
    def executions(job):
        return [execution("2026-12-03", 1)] if job in done else []

    assert run.scheduled_steps(now, executions) == steps


def test_main_scheduled_runs_today_s_missing_steps(monkeypatch, capsys):
    monkeypatch.setattr(run, "datetime", type("D", (), {"now": staticmethod(lambda tz: at(8, 3))}))
    monkeypatch.setattr(run, "list_executions", lambda job: [])
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: type("R", (), {"returncode": 0})())
    run.main(["--scheduled"])
    assert "Edition 2026-12-03, steps: all" in capsys.readouterr().out


def test_main_scheduled_does_nothing_before_run_time(monkeypatch, capsys):
    monkeypatch.setattr(run, "datetime", type("D", (), {"now": staticmethod(lambda tz: at(7, 3))}))
    monkeypatch.setattr(run.subprocess, "run", lambda c, check: pytest.fail("ran a command"))
    run.main(["--scheduled"])
    assert "Nothing to do" in capsys.readouterr().out


def test_executions_are_read_from_gcloud(monkeypatch):
    answers = {"index": (0, '[{"status": {"succeededCount": 1}}]'), "load-posts": (1, "")}
    monkeypatch.setattr(run.subprocess, "run", lambda c, **kw: type(
        "R", (), {"returncode": answers[c[6]][0], "stdout": answers[c[6]][1]})())  # fmt: skip
    assert run.list_executions("index") == [{"status": {"succeededCount": 1}}]
    assert run.list_executions("load-posts") == []  # no job yet, or gcloud failed


def test_main_needs_a_day_unless_scheduled():
    with pytest.raises(SystemExit):
        run.main([])


def test_the_prune_runs_index_with_its_own_short_time_limit():
    (_, prune) = run.plan(DAY, "papers")[-1]
    assert prune[prune.index("--args") + 1] == "python,main.py,--prune"
    assert prune[prune.index("--task-timeout") + 1] == f"{run.PRUNE_MINUTES}m"
