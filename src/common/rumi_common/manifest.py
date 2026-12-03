"""Run manifests: which data and code each step run used and produced.

    run = Run("process_papers", params={"day": "2026-10-09"})
    run.add_input(paths.items_file("arxiv", day))
    ...  # write the chunks, each with run_id=run.run_id
    run.add_output(paths.chunks_file("arxiv", day))
    run.save()

save() writes data/manifests/<step>/<run_id>.json. A step that crashes never reaches save(),
so every manifest describes a complete run.
"""

import hashlib
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path

from rumi_common import paths


class Run:
    def __init__(self, step: str, params: dict):
        self.step = step
        self.params = params  # e.g. the day, the categories, the model and its revision
        self.started_at = datetime.now(UTC)
        # A random suffix: two runs of a step started in the same second get different ids.
        self.run_id = f"{step}-{self.started_at:%Y%m%dT%H%M%SZ}-{secrets.token_hex(2)}"
        self.inputs = []
        self.outputs = []

    def add_input(self, path: Path) -> None:
        self.inputs.append(describe(path))

    def add_output(self, path: Path) -> None:
        self.outputs.append(describe(path))

    def save(self) -> Path:
        manifest = {
            "run_id": self.run_id,
            "step": self.step,
            "started_at": self.started_at.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            # The git commit the image was built from, passed in by `make run`.
            "code_version": os.environ.get("GIT_COMMIT", "unknown"),
            "params": self.params,
            "inputs": self.inputs,
            "outputs": self.outputs,
        }
        path = paths.manifest_file(self.step, self.run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x") as f:  # "x" fails rather than overwrite an existing manifest
            json.dump(manifest, f, indent=2)
        return path


def describe(path: Path) -> dict:
    """A file or folder's path and SHA-256 checksum, plus the record count of a JSONL file."""
    if path.is_dir():
        # One checksum for the whole folder, covering every file's name and content.
        digest = hashlib.sha256()
        for file in sorted(path.rglob("*")):
            if file.is_file():
                digest.update(f"{file.relative_to(path)} {sha256(file)}\n".encode())
        checksum = digest.hexdigest()
    else:
        checksum = sha256(path)
    info = {"path": paths.relative(path), "sha256": checksum}
    if path.suffix == ".jsonl":
        with path.open() as f:
            info["records"] = sum(1 for _ in f)
    return info


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
