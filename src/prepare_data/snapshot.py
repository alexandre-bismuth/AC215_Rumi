"""Write a training-data snapshot (ADR 0022): {train,val,test}.jsonl and manifest.json.

One row per (user, paper, rating): profile_id, split, profile_text, item_id, title, abstract,
label (1 = 👍, 0 = 👎), rated_at. Ids carry their source, as in the data model (ADR 0001):
arxiv:2410.01234, scholar_inbox:7318.

A snapshot is never edited: writing into a folder that already holds one fails, so a new
version needs a new name. manifest.json is written last, so a folder without one is incomplete.
"""

import hashlib
import json
from pathlib import Path

import pandas as pd

SPLITS = ["train", "val", "test"]
FILES = [f"{name}.jsonl" for name in SPLITS] + ["manifest.json"]


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ensure_new(out: Path) -> None:
    """Stop before any work if `out` already holds a snapshot."""
    existing = [name for name in FILES if (out / name).exists()]
    if existing:
        raise SystemExit(f"{out} already holds {', '.join(existing)}: pick a new snapshot name")


def snapshot_rows(
    rows: pd.DataFrame, texts: dict[str, str], papers: dict[str, dict]
) -> dict[str, list[dict]]:
    """Each split's rows in ADR 0022's format, sorted by user, then time, then paper."""
    ordered = rows.sort_values(["user_id", "rated_at", "arxiv_id"])
    by_split = {name: [] for name in SPLITS}
    for r in ordered.itertuples(index=False):
        paper = papers[r.arxiv_id]
        by_split[r.split].append(
            {
                "profile_id": f"scholar_inbox:{r.user_id}",
                "split": r.split,
                "profile_text": texts[r.user_id],
                "item_id": f"arxiv:{r.arxiv_id}",
                "title": paper["title"],
                "abstract": paper["abstract"],
                "label": int(r.label),
                "rated_at": r.rated_at.isoformat(),
            }
        )
    return by_split


def write_snapshot(out: Path, rows_by_split: dict[str, list[dict]], manifest: dict) -> dict:
    """Write the three JSONL files, then manifest.json with each file's row count and checksum."""
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in SPLITS:
        path = out / f"{name}.jsonl"
        with path.open("x") as f:  # "x" fails rather than overwrite
            for row in rows_by_split[name]:
                f.write(json.dumps(row) + "\n")  # ASCII-only JSON: no encoding surprises
        files[path.name] = {"rows": len(rows_by_split[name]), "sha256": sha256(path)}
    manifest = {**manifest, "files": files}
    with (out / "manifest.json").open("x") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    return manifest
