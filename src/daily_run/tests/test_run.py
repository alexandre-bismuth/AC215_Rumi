"""The run's steps, what a start sends the workflow, and resuming from the jobs' real execution
records, with gcloud replaced by fakes."""

import json
import re
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

import pytest
import run
import yaml
from rumi_common.days import EASTERN, RUN_TIME

DAY = date(2026, 12, 3)
HERE = Path(__file__).parent
# 12/03's executions, as `gcloud run jobs executions list --format json` gave them, one a line, cut
# to the fields read: a 5-paper test, then the whole edition, whose index ran out of time (the morning);
# then two 1-paper tests and the recovery, every step again from ingest-papers.
RECORDS = [json.loads(line) for line in (HERE / "data" / "executions-2026-12-03.jsonl").open()]


def until(end: str) -> list[dict]:
    return [r for r in RECORDS if r["metadata"]["creationTimestamp"] < end]


MORNING = until("2026-12-04T02")
# 12/03 ran before process-papers shared the papers between tasks: its steps had no merge.
STEPS_THEN = [step for step in run.STEPS if step.args[:1] != ("--merge",)]


def names(steps: list[run.Step]) -> list[str]:
    return [run.name(step) for step in steps]


def test_a_run_goes_papers_then_sources_then_comments():
    assert names(run.STEPS) == [
        "ingest-papers",
        "process-papers",
        "process-papers --merge 4",
        "index",
        "index --prune",
        "ingest-hn",
        "ingest-hn --refresh (the edition before)",
        "load-posts (the edition before)",
        "load-posts",
    ]
    assert [step.group for step in run.STEPS] == ["papers"] * 5 + ["comments"] * 4


def test_the_workflow_gets_each_step_with_its_settings():
    steps = run.argument(DAY, run.STEPS)["steps"]
    refresh = steps[6]
    assert refresh["args"] == ["python", "main.py", "--refresh"]  # names the program too
    assert refresh["days_before"] == 1 and not refresh["chained"]
    assert steps[0]["args"] == [] and steps[0]["chained"]
    # Its own limit for each attempt, and the wait covers every attempt plus a start.
    assert steps[1]["timeout"] == "5400s" and steps[1]["wait"] == 5400 + 300  # process-papers
    assert steps[0]["timeout"] == "2700s" and steps[0]["wait"] == 2 * 2700 + 300  # one retry


def test_the_papers_are_shared_between_tasks_then_one_task_joins_their_parts():
    _, convert, merge, *others = run.argument(DAY, run.STEPS)["steps"]
    assert convert["tasks"] == run.PAPER_TASKS == 4 and convert["args"] == []
    assert merge["job"] == "process-papers" and merge["chained"] and merge["tasks"] == 1
    assert merge["args"] == ["python", "main.py", "--merge", "4"]  # told how many parts to join
    assert merge["timeout"] == f"{run.MERGE_MINUTES * 60}s"
    assert all(step["tasks"] == 1 for step in others)


def test_the_prune_runs_index_with_its_own_short_time_limit():
    prune = run.argument(DAY, run.STEPS)["steps"][4]
    assert prune["args"] == ["python", "main.py", "--prune"] and prune["chained"]
    assert prune["timeout"] == f"{run.PRUNE_MINUTES * 60}s"


def test_a_test_marks_every_step_writes_in_its_own_folder_and_stops_before_the_database():
    argument = run.argument(DAY, run.TEST_STEPS, max_papers=5)
    # The merge too: a test tries the tasks and their parts as an edition does.
    assert [step["name"] for step in argument["steps"]] == [
        "ingest-papers", "process-papers", "process-papers --merge 4"]  # fmt: skip
    for step in argument["steps"]:
        assert step["env"] == [
            {"name": "RUMI_MAX_PAPERS", "value": "5"},
            {"name": "RUMI_DATA_DIR", "value": "/data/test"},  # under the bucket, mounted at /data
        ]


def test_only_a_test_writes_elsewhere_than_the_edition_s_folder():
    (_, schedule) = run.deploy_commands(schedule=True, exists=True)
    for argument in [run.argument(DAY, run.STEPS), run.argument(None, run.STEPS),
                     json.loads(json.loads(schedule[schedule.index("--message-body") + 1])["argument"])]:  # fmt: skip
        assert all(step["env"] == [] for step in argument["steps"])


def test_the_schedule_starts_today_s_edition_after_run_time_in_eastern_time():
    (_, schedule) = run.deploy_commands(schedule=True, exists=False)
    assert schedule[3] == "create"
    flag = {key: schedule[i + 1] for i, key in enumerate(schedule) if key.startswith("--")}
    minute, hour = map(int, flag["--schedule"].split()[:2])
    start = datetime.combine(DAY, RUN_TIME).replace(hour=hour, minute=minute)
    assert 0 < (start - datetime.combine(DAY, RUN_TIME)).total_seconds() <= 5 * 60
    assert flag["--time-zone"] == EASTERN.key
    argument = json.loads(json.loads(flag["--message-body"])["argument"])
    assert "day" not in argument and len(argument["steps"]) == len(run.STEPS)
    assert run.deploy_commands(schedule=True, exists=True)[1][3] == "update"


def test_the_workflow_is_yaml_whose_expressions_survive_parsing():
    """An unquoted ": " inside ${...} breaks the YAML: gcloud would refuse it at deploy."""
    steps = yaml.safe_load((HERE.parent / "workflow.yaml").read_text())["main"]["steps"]
    assert [next(iter(step)) for step in steps][-2:] == ["fail_at_the_end", "done"]


def test_the_workflow_reads_only_what_run_py_writes():
    """workflow.yaml and run.argument are one contract: every field the workflow reads exists."""
    lines = (HERE.parent / "workflow.yaml").read_text().splitlines()
    source = "\n".join(line.split("#")[0] for line in lines)  # without the comments
    argument = run.argument(DAY, run.STEPS)
    assert set(re.findall(r"(?<![\w.])step\.(\w+)", source)) == set(argument["steps"][0])
    assert set(re.findall(r"(?<![\w.])run\.(\w+)", source)) <= set(argument)


def executions(records: list[dict] = MORNING) -> list[run.Execution]:
    return [run.execution(record) for record in records]


def test_the_records_show_each_execution_s_day_and_arguments():
    by_name = {r["metadata"]["name"]: run.execution(r) for r in RECORDS}
    refresh = by_name["ingest-hn-tw4rp"]
    assert (refresh.day, refresh.args) == ("2026-12-02", ("python", "main.py", "--refresh"))
    assert not by_name["index-nwwf5"].succeeded  # ran out of time
    assert by_name["ingest-papers-wx2mf"].test  # the 5-paper test
    assert by_name["index-cvkwz"].args == ("python", "main.py", "--prune")


def test_a_recovery_of_12_03_resumes_at_index_and_loads_the_comments_again():
    """The real morning: index failed, then the comments loaded with no paper of the day to link
    to. A recovery runs index and everything after it, not the hour of conversion before."""
    assert names(run.unfinished(DAY, STEPS_THEN, executions())) == names(STEPS_THEN[2:])


def test_a_step_that_ran_before_what_it_reads_runs_again():
    """The 5-paper test's process-papers succeeded for 12/03, but before the whole edition's
    ingest-papers: without the whole edition's own process-papers, that step is unfinished."""
    whole = "process-papers-4b7xb"
    done = [run.execution(r) for r in MORNING if r["metadata"]["name"] != whole]
    assert names(run.unfinished(DAY, STEPS_THEN, done))[0] == "process-papers"


def test_after_the_recovery_12_03_is_done():
    assert run.unfinished(DAY, STEPS_THEN, executions(RECORDS)) == []


def test_a_test_since_changes_nothing():
    """12/04's two 1-paper tests of 12/03, marked as a test's steps now are: they wrote in their
    own folder, so the edition still resumes at index, as it did before them."""
    tests = [replace(e, test=True) for e in executions(until("2026-12-04T05:13"))
             if e.created > datetime.fromisoformat("2026-12-04T02:00Z") and e.job != "index"]  # fmt: skip
    assert len(tests) == 4
    assert names(run.unfinished(DAY, STEPS_THEN, [*executions(), *tests])) == names(STEPS_THEN[2:])


@pytest.mark.parametrize(("missing", "resume"), [("index-cvkwz", "index --prune"),
                                                 ("index-bjntd", "index")])  # fmt: skip
def test_index_and_the_prune_are_separate_steps(missing, resume):
    """One job, one day: only the arguments tell them apart."""
    records = [r for r in RECORDS if r["metadata"]["name"] != missing]
    assert names(run.unfinished(DAY, STEPS_THEN, executions(records)))[0] == resume


def test_a_failed_source_makes_the_comments_unfinished_even_after_load_posts_succeeded():
    failed_hn = [replace(e, succeeded=False) if e.job == "ingest-hn" and not e.args else e
                 for e in executions(RECORDS)]  # fmt: skip
    assert names(run.unfinished(DAY, STEPS_THEN, failed_hn))[0] == "ingest-hn"


def test_the_latest_execution_decides():
    done = executions(RECORDS)
    index = next(e for e in done if e.job == "index" and not e.args)
    later_failure = replace(
        index, succeeded=False, created=datetime(2026, 12, 4, 2, tzinfo=EASTERN)
    )
    assert names(run.unfinished(DAY, STEPS_THEN, [*done, later_failure]))[0] == "index"


def test_an_execution_succeeded_only_if_every_task_did():
    """Cloud Run counts tasks: 3 of process-papers' 4 succeeding is a failed execution."""
    record = next(r for r in RECORDS if r["metadata"]["name"] == "process-papers-4b7xb")
    assert run.execution(record).succeeded  # one task, as every execution of 12/03
    four = {**record, "spec": {**record["spec"], "taskCount": 4}}
    assert not run.execution(
        {**four, "status": {**record["status"], "succeededCount": 3}}
    ).succeeded
    assert run.execution({**four, "status": {**record["status"], "succeededCount": 4}}).succeeded


def test_the_parts_are_joined_after_every_conversion():
    """With today's steps, 12/03 lacks the merge: it resumes there, and a merge that ran before
    the latest process-papers ended runs again."""
    assert (
        names(run.unfinished(DAY, run.STEPS, executions(RECORDS)))[0] == "process-papers --merge 4"
    )
    convert = next(e for e in executions(RECORDS) if e.job == "process-papers" and not e.test)
    merge = replace(convert, args=("python", "main.py", "--merge", "4"))  # as its record would be
    early = replace(merge, created=convert.created, ended=convert.created)
    late = replace(merge, created=convert.ended, ended=convert.ended)
    assert (
        names(run.unfinished(DAY, run.STEPS[:3], [*executions(RECORDS), early]))[0]
        == "process-papers --merge 4"
    )
    assert run.unfinished(DAY, run.STEPS[:3], [*executions(RECORDS), late]) == []


def test_nothing_ran_means_everything():
    assert run.unfinished(DAY, run.STEPS, []) == run.STEPS


class FakeGcloud:
    """Answers `executions list` with 12/03's morning, `scheduler describe` with `scheduled`,
    and records every other command."""

    def __init__(self, scheduled: bool = False) -> None:
        self.scheduled, self.ran = scheduled, []

    def __call__(self, command, check=False, capture_output=False, text=False):
        if command[1:4] == ["run", "jobs", "executions"]:
            return type("R", (), {"returncode": 0, "stdout": json.dumps(MORNING)})()
        if command[1:4] == ["scheduler", "jobs", "describe"]:
            stderr = "" if self.scheduled else "ERROR: (gcloud.scheduler.jobs.describe) NOT_FOUND"
            return type("R", (), {"returncode": 0 if self.scheduled else 1, "stderr": stderr})()
        self.ran.append(command)
        return type("R", (), {"returncode": 0})()


def test_main_starts_what_the_edition_still_needs_and_returns(monkeypatch, capsys):
    monkeypatch.setattr(run, "STEPS", STEPS_THEN)
    gcloud = FakeGcloud()
    monkeypatch.setattr(run.subprocess, "run", gcloud)
    with pytest.raises(SystemExit) as end:
        run.main(["--day", "2026-12-03"])
    assert end.value.code == 0
    (command,) = gcloud.ran
    assert command[:4] == ["gcloud", "workflows", "execute", "daily-run"]
    argument = json.loads(command[command.index("--data") + 1])
    assert argument["day"] == "2026-12-03" and argument["steps"][0]["job"] == "index"
    assert "papers: index" in capsys.readouterr().out


def test_main_all_and_dry_run_start_nothing(monkeypatch, capsys):
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    run.main(["--day", "2026-12-03", "--all", "--dry-run"])
    out = capsys.readouterr().out
    assert out.count("\n  ") == len(run.STEPS) and "gcloud workflows execute" in out


def test_main_does_nothing_when_the_edition_is_done(monkeypatch, capsys):
    monkeypatch.setattr(run, "list_executions", list)
    monkeypatch.setattr(run, "unfinished", lambda *a: [])
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    run.main(["--day", "2026-12-03"])
    assert "nothing left to run" in capsys.readouterr().out


def test_main_test_run(monkeypatch):
    gcloud = FakeGcloud()
    monkeypatch.setattr(run.subprocess, "run", gcloud)
    with pytest.raises(SystemExit):
        run.main(["--max-papers", "5"])
    argument = json.loads(gcloud.ran[0][-1])
    assert argument["day"] == datetime.now(EASTERN).date().isoformat()  # today, Eastern
    assert len(argument["steps"]) == 3


@pytest.mark.parametrize(("scheduled", "verb"), [(False, "create"), (True, "update")])
def test_main_deploys_the_workflow_and_the_schedule(monkeypatch, scheduled, verb):
    gcloud = FakeGcloud(scheduled)
    monkeypatch.setattr(run.subprocess, "run", gcloud)
    run.main(["--deploy", "--schedule"])
    assert [c[1:4] for c in gcloud.ran] == [
        ["workflows", "deploy", "daily-run"],
        ["scheduler", "jobs", verb],
    ]
    assert gcloud.ran[0][gcloud.ran[0].index("--source") + 1].endswith("workflow.yaml")


@pytest.mark.parametrize(("scheduled", "commands"), [(False, 1), (True, 2)])
def test_a_deploy_creates_no_schedule_but_keeps_one_up_to_date(monkeypatch, scheduled, commands):
    """The Run button's deploy, for a test before DAILY_RUN is on, schedules nothing; once a
    schedule exists, every deploy updates the steps in its message."""
    gcloud = FakeGcloud(scheduled)
    monkeypatch.setattr(run.subprocess, "run", gcloud)
    run.main(["--deploy"])
    assert len(gcloud.ran) == commands


def test_a_failed_look_for_the_schedule_stops_the_deploy(monkeypatch):
    """Only "not found" means no schedule: any other error must not turn into a create."""
    denied = type("R", (), {"returncode": 1, "stderr": "ERROR: PERMISSION_DENIED"})()
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: denied)
    with pytest.raises(SystemExit, match="PERMISSION_DENIED"):
        run.main(["--deploy"])


def test_a_test_needs_at_least_one_paper(monkeypatch):
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    with pytest.raises(SystemExit) as end:
        run.main(["--max-papers", "0"])
    assert end.value.code == 2  # argparse's usage error


@pytest.mark.parametrize("hour", [3, 11])
def test_midday_start_before_noon_starts_nothing(monkeypatch, capsys, hour):
    # 12/12: the 12:03 pm start of 12/11 ran at 3:37 am, before the 12/12 edition's morning start.
    monkeypatch.setattr(run, "now", lambda: datetime(2026, 12, 12, hour, 37, tzinfo=EASTERN))
    monkeypatch.setattr(run.subprocess, "run", lambda *a, **k: pytest.fail("ran a command"))
    run.main(["--midday"])
    assert "before noon: nothing started" in capsys.readouterr().out


def test_midday_start_waits_for_a_running_edition(monkeypatch, capsys):
    monkeypatch.setattr(run, "now", lambda: datetime(2026, 12, 11, 12, 3, tzinfo=EASTERN))
    monkeypatch.setattr(run, "running", lambda: True)
    monkeypatch.setattr(run, "list_executions", lambda: pytest.fail("read the records"))
    run.main(["--midday"])
    assert "An edition is running" in capsys.readouterr().out


def test_midday_start_after_noon_resumes_the_edition(monkeypatch, capsys):
    monkeypatch.setattr(run, "now", lambda: datetime(2026, 12, 11, 12, 3, tzinfo=EASTERN))
    monkeypatch.setattr(run, "running", lambda: False)
    monkeypatch.setattr(run, "list_executions", list)
    monkeypatch.setattr(run, "unfinished", lambda *a: [])
    run.main(["--midday"])
    assert "Edition 2026-12-11: nothing left to run" in capsys.readouterr().out


def test_running_reads_the_active_executions(monkeypatch):
    ran = []

    def fake(command, **kwargs):
        ran.append(command)
        return type("R", (), {"stdout": "projects/x/executions/abc\n"})()

    monkeypatch.setattr(run.subprocess, "run", fake)
    assert run.running() is True
    assert "state=ACTIVE" in ran[0]
