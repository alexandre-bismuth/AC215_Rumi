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

    chunks = read_jsonl(tmp_path / "derived/chunks/2026-10-09.jsonl", Chunk)
    figures = read_jsonl(tmp_path / "derived/figures/2026-10-09.jsonl", Figure)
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
