"""A whole run on one saved paper, offline (the in-memory tokenizer replaces Qwen's)."""

import json
import shutil
from datetime import date
from pathlib import Path

import main
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.schemas import Chunk, Figure, PaperDetails
from test_chunking import ITEM

FIXTURES = Path(__file__).parent / "fixtures"


def test_a_run_writes_chunks_figures_and_a_manifest(tmp_path, monkeypatch, word_tokenizer):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(main.chunking, "load_tokenizer", lambda: word_tokenizer)
    # What ingest_papers left for this day: the Item, its HTML and its figure files.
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
    (raw / "2610.00001" / "plots").mkdir(parents=True)
    shutil.copy(FIXTURES / "page.html", raw / "2610.00001.html")
    (raw / "2610.00001" / "x1.png").write_bytes(b"png bytes")
    (raw / "2610.00001" / "plots" / "x2.svg").write_text("<svg/>")

    main.run_day(date(2026, 10, 9))

    chunks = read_jsonl(tmp_path / "derived/chunks/2026-10-09.jsonl", Chunk)
    figures = read_jsonl(tmp_path / "derived/figures/2026-10-09.jsonl", Figure)
    assert chunks and all(c.item_id == "arxiv:2610.00001" for c in chunks)
    assert [f.path for f in figures] == [
        "derived/figures/arxiv/2610.00001/fig1.png",  # copied from raw
        "derived/figures/arxiv/2610.00001/fig2.svg",  # SVG object, copied from raw
        "derived/figures/arxiv/2610.00001/fig3.svg",  # inline TikZ, written out
    ]
    assert all((tmp_path / f.path).exists() for f in figures)
    (manifest,) = tmp_path.glob("manifests/process_papers/*.json")
    m = json.loads(manifest.read_text())
    assert [i["path"] for i in m["inputs"]] == [
        "normalized/items/arxiv/2026-10-09.jsonl",
        "raw/arxiv/2026-10-09",
    ]
    assert [o["records"] for o in m["outputs"]] == [len(chunks), 3]
