"""prepare_data: build a Scholar Inbox training-data snapshot (ADR 0022).

Reads:  Scholar Inbox's rated_papers.csv (by default, the copy in the ML bucket)
Writes: <out>/train.jsonl, val.jsonl, test.jsonl and manifest.json

The Vertex AI pipeline (src/pipeline/) runs it with one argument: --out gs://.../training-data/<snapshot>/
"""

import argparse
import logging
from pathlib import Path

from ratings import load_ratings
from splits import check, sample, split

log = logging.getLogger("prepare_data")

# The raw dataset, copied once into the ML bucket (ADR 0022). CC BY-NC-ND: never commit it.
BUCKET_RATINGS = "gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv"


def local(uri: str) -> Path:
    """A gs:// path as a file path. Vertex AI mounts each bucket at /gcs/<bucket>/, so plain file
    reads and writes reach GCS (same as src/pipeline/placeholder.py). Local paths are unchanged."""
    return Path(uri.replace("gs://", "/gcs/", 1))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a Scholar Inbox training-data snapshot")
    parser.add_argument("--out", required=True, help="snapshot folder (gs://... on Vertex)")
    parser.add_argument(
        "--ratings",
        default=BUCKET_RATINGS,
        help="rated_papers.csv; outside Vertex, pass your local copy",
    )
    parser.add_argument(
        "--sample",
        type=int,
        help="keep only N evaluation and N training users (a small snapshot); default: all",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    ratings_file, out = local(args.ratings), local(args.out)
    log.info("ratings %s -> snapshot %s", ratings_file, out)
    ratings, stats = load_ratings(ratings_file)
    when = ratings["rated_at"]
    log.info("loaded ratings: %s, rated %s to %s", stats, when.min(), when.max())

    profiles, rows = split(ratings)
    if args.sample is not None:
        profiles, rows = sample(profiles, rows, args.sample, args.sample)
    check(profiles, rows)  # stops the run if a leakage rule is broken
    for name, part in rows.groupby("split"):
        log.info(
            "%s: %d users, %d rows (%d up)",
            name,
            part["user_id"].nunique(),
            len(part),
            int(part["label"].sum()),
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    main()
