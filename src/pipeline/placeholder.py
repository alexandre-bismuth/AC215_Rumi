"""Stands in for a pipeline step until its real image exists. Takes the step's real arguments
(ADR 0022) and writes small fake outputs, so the pipeline's wiring can be tested end to end.
Vertex mounts the bucket at /gcs/<bucket>/, so plain file writes land in GCS."""

import argparse
import json
import os
import sys
from pathlib import Path


def local(uri: str) -> Path:
    return Path(uri.replace("gs://", "/gcs/", 1))


step = sys.argv[1]
parser = argparse.ArgumentParser()
for arg in [
    "--out",
    "--data",
    "--model",
    "--base-model",
    "--base-revision",
    "--epochs",
    "--lr",
    "--batch-size",
    "--wandb-project",
]:
    parser.add_argument(arg)
args = parser.parse_args(sys.argv[2:])
fake = {"placeholder": True, "step": step}

if step == "prepare-data":
    out = local(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for split in ["train", "val", "test"]:
        row = {
            "profile_id": f"fake-{split}",
            "split": split,
            "profile_text": "Retrieval for science.",
            "item_id": "2410.00001",
            "title": "A paper",
            "abstract": "An abstract.",
            "label": 1,
            "rated_at": "2025-01-01",
        }
        (out / f"{split}.jsonl").write_text(json.dumps(row) + "\n")
    (out / "manifest.json").write_text(json.dumps(fake))
elif step == "train":
    rows = (
        (local(args.data) / "train.jsonl").read_text().splitlines()
    )  # fails if prepare didn't run
    out = local(args.out)
    (out / "model").mkdir(parents=True, exist_ok=True)
    gpu = os.path.exists("/dev/nvidia0")  # checks the L4 is attached
    (out / "manifest.json").write_text(
        json.dumps({**fake, "train_rows": len(rows), "gpu": gpu, **vars(args)})
    )
elif step == "evaluate":
    assert (local(args.model).parent / "manifest.json").exists(), "no trained model"
    zero = {"mean": 0.0, "ci95": [0.0, 0.0]}  # evaluate.py's shape, so register can read it
    systems = ["random", "bm25", "base", "fine_tuned", "fine_tuned_minus_base"]
    scores = dict.fromkeys(systems, zero)
    result = {**fake, "data": args.data, "metrics": {"ndcg@5": scores, "ndcg@10": scores}}
    local(args.out).write_text(json.dumps(result))

print(f"placeholder {step}: done", vars(args))
