import json
from datetime import date

from rumi_common import paths
from rumi_common.manifest import Run


def test_a_manifest_records_inputs_outputs_and_code(monkeypatch):
    monkeypatch.setenv("GIT_COMMIT", "abc1234")
    day = date(2026, 10, 9)
    raw = paths.raw_dir("arxiv", day)
    raw.mkdir(parents=True)
    (raw / "2610.00001.html").write_text("<html></html>")
    items = paths.items_file("arxiv", day)
    items.parent.mkdir(parents=True)
    items.write_text('{"a": 1}\n{"a": 2}\n')

    run = Run("ingest_papers", params={"day": "2026-10-09"})
    run.add_input(raw)
    run.add_output(items)
    manifest = json.loads(run.save().read_text())

    assert manifest["code_version"] == "abc1234"
    assert manifest["params"] == {"day": "2026-10-09"}
    assert manifest["inputs"][0]["path"] == "raw/arxiv/2026-10-09"
    assert manifest["outputs"][0]["records"] == 2


def test_a_folder_checksum_changes_when_a_file_changes(data_dir):
    (data_dir / "a.txt").write_text("one")
    run = Run("step", params={})
    run.add_input(data_dir)
    (data_dir / "a.txt").write_text("two")
    run.add_input(data_dir)
    assert run.inputs[0]["sha256"] != run.inputs[1]["sha256"]


def test_runs_started_in_the_same_second_get_their_own_manifest():
    first, second = Run("index", params={}), Run("index", params={})  # within one second
    assert first.run_id != second.run_id
    assert first.save() != second.save()  # neither overwrites nor fails
