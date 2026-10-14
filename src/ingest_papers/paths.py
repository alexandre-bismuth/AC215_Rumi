"""Where this step reads and writes data (raw -> normalized layers under /data).

Temporary: `rumi_common.paths` will replace this module once src/common is
merged. Keep every path built here so the switch touches one file.
"""

import os
from pathlib import Path

# /data inside the container (compose mounts the host's ./data there).
# Set RUMI_DATA_DIR to run locally without Docker.
DATA_DIR = Path(os.environ.get("RUMI_DATA_DIR", "/data"))


def raw_dir(source: str, date: str) -> Path:
    """Untouched downloads, e.g. /data/raw/arxiv/2026-10-09/."""
    return DATA_DIR / "raw" / source / date


def items_path(source: str, date: str) -> Path:
    """Normalized Items, one JSON per line, e.g. /data/normalized/items/arxiv/2026-10-09.jsonl."""
    return DATA_DIR / "normalized" / "items" / source / f"{date}.jsonl"


def manifest_path(step: str, run_id: str) -> Path:
    """One manifest per run, never overwritten."""
    return DATA_DIR / "manifests" / step / f"{run_id}.json"
