"""Which training run a change to `main` starts: the ML pipeline workflow
(.github/workflows/ml-pipeline.yml) asks this, then passes the answer to pipeline.py.

    python trigger.py --changed changed.txt        # a push: the files it changed, one per line
    python trigger.py --snapshot 20261106-200      # the Run button, on an existing snapshot
    python trigger.py --snapshot ""                # the Run button, with a new snapshot

Prints pipeline.py's data arguments on one line ("--snapshot <name>", or nothing when
prepare-data must make a new snapshot), or "skip" when the change needs no run.

What a push starts:
- a change in src/prepare_data/: a new snapshot (prepare-data runs), then train on it;
- a new or changed training-data/<snapshot>.dvc: train on that snapshot;
- a change in src/train/ only: train on SNAPSHOT, the snapshot automatic runs use.
Docs (*.md) and tests don't change the model, so they start nothing.
"""

import argparse
import re
from pathlib import PurePosixPath

# The snapshot a change in src/train trains on. The 200-user one takes ~30 min of L4 (under $1);
# the full one (20261106-full) ~8 h (~$8), so automatic runs use it only once the budget allows.
SNAPSHOT = "20261106-200"
NAME = re.compile(r"[A-Za-z0-9._-]+")  # a snapshot name: it goes on a command line


def snapshot_name(name: str) -> str:
    if not NAME.fullmatch(name):
        raise ValueError(f"not a snapshot name: {name!r}")
    return name


# The files of src/train that its image holds (src/train/Dockerfile): only they change the trained
# model. feedback_eval.py, for one, is an offline test, not part of training.
TRAIN_IMAGE_FILES = {"train.py", "evaluate.py", "Dockerfile", "pyproject.toml", "uv.lock"}


def changes_the_model(path: str) -> bool:
    """False for docs and tests, and for src/train files outside its image: the trained model
    would be the same."""
    if path.startswith("src/train/"):
        return path.removeprefix("src/train/") in TRAIN_IMAGE_FILES
    return not path.endswith(".md") and "/tests/" not in path


def decide(changed: list[str]) -> list[str] | None:
    """pipeline.py's data arguments for a push that changed these files; None: no run."""
    changed = [path for path in changed if changes_the_model(path)]
    if any(path.startswith("src/prepare_data/") for path in changed):
        return []  # a new snapshot, made by prepare-data from this commit's code
    snapshots = sorted(
        PurePosixPath(path).stem
        for path in changed
        if path.startswith("training-data/") and path.endswith(".dvc")
    )
    if snapshots:  # names start with their date, so the last one is the newest
        return ["--snapshot", snapshot_name(snapshots[-1])]
    if any(path.startswith("src/train/") for path in changed):
        return ["--snapshot", SNAPSHOT]
    return None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--changed", help="file listing a push's changed paths, one per line")
    source.add_argument("--snapshot", help="Run button: a snapshot name, or empty for a new one")
    args = parser.parse_args(argv)
    if args.changed is not None:
        with open(args.changed) as f:
            result = decide([line.strip() for line in f if line.strip()])
    else:
        result = ["--snapshot", snapshot_name(args.snapshot)] if args.snapshot else []
    print("skip" if result is None else " ".join(result))


if __name__ == "__main__":
    main()
