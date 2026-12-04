from datetime import date

from rumi_common import paths


def test_layout(data_dir):
    day = date(2026, 10, 9)
    assert paths.items_file("arxiv", day) == data_dir / "normalized/items/arxiv/2026-10-09.jsonl"
    assert paths.figures_dir("arxiv:2610.00001") == data_dir / "derived/figures/arxiv/2610.00001"
    assert paths.chunks_file("arxiv", day) == data_dir / "derived/chunks/arxiv/2026-10-09.jsonl"
    assert paths.vectors_file("arxiv", day) == data_dir / "derived/vectors/arxiv/2026-10-09.npz"
    assert paths.figures_file("arxiv", day) == data_dir / "derived/figures/arxiv/2026-10-09.jsonl"
    assert paths.relative(paths.links_file("hn", day)) == "derived/links/hn/2026-10-09.jsonl"


def test_a_days_sources_are_the_folders_with_a_file_for_it(data_dir):
    day = date(2026, 10, 9)
    for source, file_day in [("hn", day), ("arxiv", day), ("lobsters", date(2026, 10, 8))]:
        paths.items_file(source, file_day).parent.mkdir(parents=True, exist_ok=True)
        paths.items_file(source, file_day).write_text("")
    assert paths.item_sources(day) == ["arxiv", "hn"]
