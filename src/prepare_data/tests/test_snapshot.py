import json

import pandas as pd
import pytest
from snapshot import ensure_new, sha256, snapshot_rows, write_snapshot

ROWS = pd.DataFrame(
    {
        "user_id": ["7", "7", "9"],
        "split": ["train", "train", "test"],
        "arxiv_id": ["2410.00002", "hep-th/9901001", "2410.00003"],
        "label": [0, 1, 1],
        "rated_at": pd.to_datetime(["2024-03-02 00:00", "2024-03-01 00:00", "2024-10-01 12:30"]),
    }
)
TEXTS = {"7": "I work on strings.", "9": "I work on retrieval."}
PAPERS = {
    i: {"arxiv_id": i, "title": f"Title {i}", "abstract": f"Abstract {i}."}
    for i in ["2410.00002", "hep-th/9901001", "2410.00003"]
}


def test_rows_follow_adr_0022_with_source_prefixed_ids():
    by_split = snapshot_rows(ROWS, TEXTS, PAPERS)
    assert [len(by_split[s]) for s in ["train", "val", "test"]] == [2, 0, 1]
    first = by_split["train"][0]  # the user's earliest rating comes first
    assert first == {
        "profile_id": "scholar_inbox:7",
        "split": "train",
        "profile_text": "I work on strings.",
        "item_id": "arxiv:hep-th/9901001",
        "title": "Title hep-th/9901001",
        "abstract": "Abstract hep-th/9901001.",
        "label": 1,
        "rated_at": "2024-03-01T00:00:00",
    }
    assert by_split["test"][0]["rated_at"] == "2024-10-01T12:30:00"


def test_write_snapshot_writes_three_files_then_the_manifest(tmp_path):
    out = tmp_path / "20261106-200"
    manifest = write_snapshot(out, snapshot_rows(ROWS, TEXTS, PAPERS), {"snapshot": out.name})
    assert sorted(p.name for p in out.iterdir()) == [
        "manifest.json",
        "test.jsonl",
        "train.jsonl",
        "val.jsonl",
    ]
    assert (out / "val.jsonl").read_text() == ""
    on_disk = json.loads((out / "manifest.json").read_text())
    assert on_disk == manifest and on_disk["snapshot"] == "20261106-200"
    assert on_disk["files"]["train.jsonl"] == {"rows": 2, "sha256": sha256(out / "train.jsonl")}
    assert [
        json.loads(line)["label"] for line in (out / "train.jsonl").read_text().splitlines()
    ] == [1, 0]


def test_the_same_input_writes_the_same_bytes(tmp_path):
    for name in ["a", "b"]:
        write_snapshot(tmp_path / name, snapshot_rows(ROWS, TEXTS, PAPERS), {})
    for file in ["train.jsonl", "val.jsonl", "test.jsonl", "manifest.json"]:
        assert (tmp_path / "a" / file).read_bytes() == (tmp_path / "b" / file).read_bytes()


def test_a_snapshot_is_never_overwritten(tmp_path):
    out = tmp_path / "snap"
    ensure_new(out)  # nothing there yet
    write_snapshot(out, snapshot_rows(ROWS, TEXTS, PAPERS), {})
    with pytest.raises(SystemExit, match="already holds"):
        ensure_new(out)
    with pytest.raises(SystemExit, match="already holds"):
        write_snapshot(out, snapshot_rows(ROWS, TEXTS, PAPERS), {})


def test_a_retry_rewrites_what_a_stopped_run_left(tmp_path):
    out = tmp_path / "snap"
    out.mkdir()
    (out / "train.jsonl").write_text('{"half": ')  # stopped halfway: no manifest
    (out / ".val.jsonl.tmp").write_text("partial")
    ensure_new(out)  # no manifest: not a snapshot yet
    write_snapshot(out, snapshot_rows(ROWS, TEXTS, PAPERS), {})
    assert len((out / "train.jsonl").read_text().splitlines()) == 2
    assert sorted(p.name for p in out.iterdir()) == [
        "manifest.json", "test.jsonl", "train.jsonl", "val.jsonl"]  # fmt: skip
