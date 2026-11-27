"""Write a training-data snapshot: {train,val,test}.jsonl and manifest.json.

One row per (user, paper, rating): profile_id, split, profile_text, item_id, title, abstract,
label (1 = 👍, 0 = 👎), rated_at. Ids carry their source, as everywhere in Rumi's data:
arxiv:2410.01234, scholar_inbox:7318.

A snapshot is never edited: writing into a folder that already holds one fails, so a new
version needs a new name. manifest.json is written last, so a folder without one is incomplete:
a run stopped halfway, whose files a retry rewrites.
"""

import hashlib
import json
from pathlib import Path

import pandas as pd

SPLITS = ["train", "val", "test"]


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def ensure_new(out: Path) -> None:
    """Stop before any work if `out` already holds a whole snapshot (its manifest)."""
    if (out / "manifest.json").exists():
        raise SystemExit(f"{out} already holds a snapshot: pick a new snapshot name")


def write_whole(path: Path, lines) -> None:
    """Write to a temporary name, then rename: a run stopped halfway (on the bucket mount too)
    leaves no half file."""
    tmp = path.with_name(f".{path.name}.tmp")
    with tmp.open("w") as f:
        f.writelines(lines)
    tmp.replace(path)


def snapshot_rows(
    rows: pd.DataFrame, texts: dict[str, str], papers: dict[str, dict]
) -> dict[str, list[dict]]:
    """Each split's rows in the format above, sorted by user, then time, then paper."""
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
    ensure_new(out)  # never over a whole snapshot
    out.mkdir(parents=True, exist_ok=True)
    files = {}
    for name in SPLITS:
        path = out / f"{name}.jsonl"
        # ASCII-only JSON: no encoding surprises
        write_whole(path, (json.dumps(row) + "\n" for row in rows_by_split[name]))
        files[path.name] = {"rows": len(rows_by_split[name]), "sha256": sha256(path)}
    manifest = {**manifest, "files": files}
    write_whole(out / "manifest.json", [json.dumps(manifest, indent=2) + "\n"])
    return manifest
