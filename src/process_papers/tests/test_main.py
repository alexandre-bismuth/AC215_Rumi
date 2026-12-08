"""A whole run on one saved paper, offline (the in-memory tokenizer replaces Qwen's)."""

import json
import shutil
from datetime import date
from pathlib import Path

import main
import pytest
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.schemas import Chunk, Figure, PaperDetails
from test_chunking import ITEM

FIXTURES = Path(__file__).parent / "fixtures"


def test_a_run_writes_chunks_figures_and_a_manifest(tmp_path, monkeypatch, word_tokenizer):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    # What ingest_papers left for this day: the Item and its HTML (no figure files).
    details = PaperDetails(
        authors=["A. Author"],
        categories=["cs.CL"],
        primary_category="cs.CL",
        version=1,
        updated_at="2026-10-09T00:00:00Z",
        fulltext_format="html",
        license="CC BY 4.0",
    )
    write_jsonl(
        tmp_path / "normalized/items/arxiv/2026-10-09.jsonl",
        [ITEM.model_copy(update={"details": details})],
    )
    raw = tmp_path / "raw/arxiv/2026-10-09/html"
    raw.mkdir(parents=True)
    shutil.copy(FIXTURES / "page.html", raw / "2610.00001.html")

    main.run_day(date(2026, 10, 9))

    chunks = read_jsonl(tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl", Chunk)
    figures = read_jsonl(tmp_path / "derived/figures/arxiv/2026-10-09.jsonl", Figure)
    assert chunks and all(c.item_id == "arxiv:2610.00001" for c in chunks)
    assert [(f.url, f.path) for f in figures] == [
        ("https://arxiv.org/html/2610.00001v1/x1.png", None),
        ("https://arxiv.org/html/2610.00001v1/plots/x2.svg", None),  # SVG <object>
        (None, "derived/figures/arxiv/2610.00001/fig3.svg"),  # inline TikZ, written out
    ]
    assert (tmp_path / figures[2].path).exists()
    assert {"fig1", "fig2", "fig3"} <= {f.split("#")[1] for c in chunks for f in c.figure_ids}
    (manifest,) = tmp_path.glob("manifests/process_papers/*.json")
    m = json.loads(manifest.read_text())
    assert [i["path"] for i in m["inputs"]] == [
        "normalized/items/arxiv/2026-10-09.jsonl",
        "raw/arxiv/2026-10-09",
    ]
    assert [o["records"] for o in m["outputs"]] == [len(chunks), 3]


def saved_day(tmp_path, ids: list[str]) -> None:
    """The day as ingest_papers left it: these papers, each with the fixture page as its HTML."""
    details = PaperDetails(authors=["A. Author"], categories=["cs.CL"], primary_category="cs.CL",
                           version=1, updated_at="2026-10-09T00:00:00Z", fulltext_format="html",
                           license=None)  # fmt: skip
    items = [ITEM.model_copy(update={"item_id": f"arxiv:{i}", "details": details}) for i in ids]
    write_jsonl(tmp_path / "normalized/items/arxiv/2026-10-09.jsonl", items)
    raw = tmp_path / "raw/arxiv/2026-10-09/html"
    raw.mkdir(parents=True)
    for i in ids:
        shutil.copy(FIXTURES / "page.html", raw / f"{i}.html")


def test_a_paper_that_fails_is_skipped_and_the_day_goes_on(tmp_path, monkeypatch, word_tokenizer):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    saved_day(tmp_path, ["2610.00001", "2610.00002", "2610.00003"])
    convert_html = main.convert.convert_html

    def unusual_paper(converter, article, name):  # any error, not only Docling's
        if name == "2610.00002.html":
            raise RuntimeError("a bug on an unusual paper")
        return convert_html(converter, article, name)

    monkeypatch.setattr(main.convert, "convert_html", unusual_paper)
    main.run_day(date(2026, 10, 9))
    chunks = read_jsonl(tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl", Chunk)
    assert {c.item_id for c in chunks} == {"arxiv:2610.00001", "arxiv:2610.00003"}


def test_most_papers_failing_stops_before_writing_the_day(tmp_path, monkeypatch, word_tokenizer):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    saved_day(tmp_path, ["2610.00001", "2610.00002"])

    def broken(converter, article, name):
        raise RuntimeError("a bug")

    monkeypatch.setattr(main.convert, "convert_html", broken)
    with pytest.raises(SystemExit, match="2 of 2 papers failed"):
        main.run_day(date(2026, 10, 9))
    assert not (tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl").exists()


def test_tasks_share_the_day_and_a_merge_joins_their_parts(tmp_path, monkeypatch, word_tokenizer):
    """Three tasks, as Cloud Run starts them, then the merge: the day's files hold what one task
    alone would have written, and index reads nothing else."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    ids = [f"2610.0000{n}" for n in range(1, 6)]
    saved_day(tmp_path, ids)
    day, chunks_file = date(2026, 10, 9), tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl"
    for task in range(3):
        monkeypatch.setenv("CLOUD_RUN_TASK_INDEX", str(task))
        monkeypatch.setenv("CLOUD_RUN_TASK_COUNT", "3")
        main.run_day(day, *main.this_task())
    assert not chunks_file.exists()  # only parts so far
    first = read_jsonl(chunks_file.with_name("2026-10-09.part-1-of-3.jsonl"), Chunk)
    assert {c.item_id for c in first} == {"arxiv:2610.00001", "arxiv:2610.00004"}  # every third

    main.merge(day, 3)
    merged = read_jsonl(chunks_file, Chunk)
    figures = read_jsonl(tmp_path / "derived/figures/arxiv/2026-10-09.jsonl", Figure)
    assert {c.item_id for c in merged} == {f"arxiv:{i}" for i in ids}
    assert {f.item_id for f in figures} == {f"arxiv:{i}" for i in ids}
    for path in tmp_path.glob("manifests/process_papers/*.json"):  # each task's, then the merge's
        path.unlink()
    for name in ["chunks", "figures"]:
        for part in (tmp_path / "derived" / name / "arxiv").glob("*.part-*"):
            part.unlink()
    monkeypatch.delenv("CLOUD_RUN_TASK_INDEX")
    monkeypatch.delenv("CLOUD_RUN_TASK_COUNT")
    main.run_day(day, *main.this_task())  # alone: the whole day, straight into the day's files
    alone = read_jsonl(chunks_file, Chunk)
    assert sorted(c.chunk_id for c in alone) == sorted(c.chunk_id for c in merged)
    figures_alone = read_jsonl(tmp_path / "derived/figures/arxiv/2026-10-09.jsonl", Figure)
    assert sorted(f.figure_id for f in figures_alone) == sorted(f.figure_id for f in figures)
    assert not list(chunks_file.parent.glob("*.part-*"))


def test_a_task_with_no_paper_writes_empty_parts(tmp_path, monkeypatch, word_tokenizer):
    """A test of 1 paper, or a weekend: 4 tasks still leave 4 parts for the merge."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    saved_day(tmp_path, ["2610.00001"])
    for task in range(4):
        main.run_day(date(2026, 10, 9), task, 4)
    main.merge(date(2026, 10, 9), 4)
    chunks = read_jsonl(tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl", Chunk)
    assert {c.item_id for c in chunks} == {"arxiv:2610.00001"}


def test_a_merge_stops_when_a_part_is_missing(tmp_path, monkeypatch, word_tokenizer):
    """A task that did not finish left no part: the day's files are not written from the rest,
    neither file, even when only a figures part is missing."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    saved_day(tmp_path, ["2610.00001", "2610.00002"])
    day, chunks_file = date(2026, 10, 9), tmp_path / "derived/chunks/arxiv/2026-10-09.jsonl"
    main.run_day(day, 0, 2)
    with pytest.raises(FileNotFoundError, match="part-2-of-2"):
        main.merge(day, 2)
    assert not chunks_file.exists()
    main.run_day(day, 1, 2)
    (tmp_path / "derived/figures/arxiv/2026-10-09.part-2-of-2.jsonl").unlink()
    with pytest.raises(FileNotFoundError, match="figures/arxiv/2026-10-09.part-2-of-2"):
        main.merge(day, 2)
    assert not chunks_file.exists()
