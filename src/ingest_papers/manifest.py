"""Run manifest: which data this run read and wrote (data versioning).

Temporary: `rumi_common.manifest` will replace this module once src/common
is merged. Same fields as the team's manifest format.
"""

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from paths import manifest_path


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_run_id(step: str) -> str:
    """`<step>-<UTC timestamp>`, e.g. ingest_papers-20261014T213000Z."""
    return f"{step}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def code_version() -> str:
    """Git commit of the code. In Docker it comes from the CODE_VERSION build arg."""
    if os.environ.get("CODE_VERSION"):
        return os.environ["CODE_VERSION"]
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def write_manifest(step: str, run_id: str, started_at: str, schema_version: str,
                   params: dict, inputs: list, outputs: list) -> Path:
    manifest = {
        "run_id": run_id,
        "step": step,
        "started_at": started_at,
        "finished_at": utc_now(),
        "code_version": code_version(),
        "schema_version": schema_version,
        "params": params,
        "inputs": inputs,
        "outputs": outputs,
        "models": [],  # this step uses no model
    }
    path = manifest_path(step, run_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    return path
