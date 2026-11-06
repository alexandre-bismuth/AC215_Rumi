"""prepare_data: build a Scholar Inbox training-data snapshot (ADR 0022).

Reads:  Scholar Inbox's rated_papers.csv (by default, the copy in the ML bucket)
Writes: <out>/train.jsonl, val.jsonl, test.jsonl and manifest.json

The Vertex AI pipeline (src/pipeline/) runs it with one argument: --out gs://.../training-data/<snapshot>/
"""

import argparse
import logging
import os
from pathlib import Path

from metadata import ArxivApi, fetch_metadata
from profiles import gemini_client, write_profiles
from ratings import load_ratings
from splits import check, sample, split

log = logging.getLogger("prepare_data")

# The raw dataset, copied once into the ML bucket (ADR 0022). CC BY-NC-ND: never commit it.
BUCKET_RATINGS = "gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv"
# Titles and abstracts fetched from arXiv, kept between runs (ADR 0024).
BUCKET_CACHE = "gs://rumi-ac215-ml/scholar_inbox/cache/"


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
        "--cache",
        default=BUCKET_CACHE,
        help="folder of cached arXiv titles and abstracts; outside Vertex, a local folder",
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

    # arXiv asks for a contact address in the User-Agent; it comes from the environment (.env).
    email = os.environ.get("ARXIV_CONTACT_EMAIL")
    if not email:
        raise SystemExit("Set ARXIV_CONTACT_EMAIL: arXiv asks for a contact address.")
    api = ArxivApi(email)
    try:
        ids = sorted(set(profiles["arxiv_id"]) | set(rows["arxiv_id"]))
        papers, paper_stats = fetch_metadata(ids, local(args.cache) / "metadata.jsonl", api)
    finally:
        api.close()
    log.info("titles and abstracts: %s", paper_stats)
    unknown = [i for i, paper in papers.items() if paper is None]
    if unknown:  # none expected; stop and decide rather than drop rows silently
        raise SystemExit(f"{len(unknown)} papers unknown to arXiv, e.g. {unknown[:5]}")

    # Gemini writes one profile per user; the key comes from the environment, as for /context-search.
    key_file = os.environ.get("LLM_KEY_FILE", "/secrets/llm-service-account.json")
    texts, profile_stats = write_profiles(
        profiles, papers, local(args.cache) / "profiles.jsonl", gemini_client(key_file)
    )
    log.info("profiles: %s", profile_stats)
    if set(texts) != set(rows["user_id"]):
        raise SystemExit("every user with rows needs a profile")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # httpx logs every request with its full URL (100 paper ids each); keep only its warnings.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
