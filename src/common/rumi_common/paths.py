"""Where every file lives in the data folder. Only this module builds data paths.

Dates name an edition (rumi_common/days.py): what arrived from the daily run's hour (RUN_TIME)
the day before to that hour on that date; the example day and the benchmark days are submission
days. Re-running a day rewrites the same files.
"""

import os
from datetime import date
from pathlib import Path


def data_dir() -> Path:
    # /data inside containers; set RUMI_DATA_DIR to use another folder (tests, local runs).
    return Path(os.environ.get("RUMI_DATA_DIR", "/data"))


def relative(path: Path) -> str:
    """The path as stored in records and manifests: relative to the data folder."""
    return path.relative_to(data_dir()).as_posix()


def raw_dir(source: str, day: date) -> Path:
    return data_dir() / "raw" / source / day.isoformat()


def items_file(source: str, day: date) -> Path:
    return data_dir() / "normalized" / "items" / source / f"{day.isoformat()}.jsonl"


def item_sources(day: date) -> list[str]:
    """The sources that wrote items for that day, e.g. ["arxiv", "hn"]."""
    files = (data_dir() / "normalized" / "items").glob(f"*/{day.isoformat()}.jsonl")
    return sorted(file.parent.name for file in files)


def chunks_file(source: str, day: date) -> Path:
    """A source's chunks of that day, e.g. derived/chunks/arxiv/2026-10-09.jsonl."""
    return data_dir() / "derived" / "chunks" / source / f"{day.isoformat()}.jsonl"


def part_file(file: Path, task: int, tasks: int) -> Path:
    """One task's part of a day's file, when several tasks share the day (process_papers), e.g.
    derived/chunks/arxiv/2026-10-09.part-1-of-4.jsonl for the first of 4 tasks."""
    return file.with_suffix(f".part-{task + 1}-of-{tasks}.jsonl")


def vectors_file(source: str, day: date) -> Path:
    """The vectors index computed for a source's chunks of that day, kept so loading the day
    again needs no GPU, e.g. derived/vectors/arxiv/2026-10-09.npz."""
    return data_dir() / "derived" / "vectors" / source / f"{day.isoformat()}.npz"


def figures_file(source: str, day: date) -> Path:
    """A source's figures of that day, e.g. derived/figures/arxiv/2026-10-09.jsonl."""
    return data_dir() / "derived" / "figures" / source / f"{day.isoformat()}.jsonl"


def figures_dir(item_id: str) -> Path:
    """One item's image files, e.g. derived/figures/arxiv/2610.13672/ (no ":" in folder names),
    next to its source's figures files."""
    source, local_id = item_id.split(":", 1)
    return data_dir() / "derived" / "figures" / source / local_id


def links_file(source: str, day: date) -> Path:
    """The links a source's items make on that day, e.g. derived/links/hn/2026-10-09.jsonl."""
    return data_dir() / "derived" / "links" / source / f"{day.isoformat()}.jsonl"


def manifest_file(step: str, run_id: str) -> Path:
    return data_dir() / "manifests" / step / f"{run_id}.json"
