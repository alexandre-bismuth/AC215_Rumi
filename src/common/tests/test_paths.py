from datetime import date

from rumi_common import paths


def test_layout(data_dir):
    day = date(2026, 10, 9)
    assert paths.items_file("arxiv", day) == data_dir / "normalized/items/arxiv/2026-10-09.jsonl"
    assert paths.figures_dir("arxiv:2610.00001") == data_dir / "derived/figures/arxiv/2610.00001"
    assert paths.relative(paths.chunks_file(day)) == "derived/chunks/2026-10-09.jsonl"
    assert paths.links_file("hn", day) == data_dir / "derived/links/hn/2026-10-09.jsonl"
