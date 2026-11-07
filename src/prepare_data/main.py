"""prepare_data: build a Scholar Inbox training-data snapshot (ADR 0022, ADR 0024).

Reads:  Scholar Inbox's rated_papers.csv (by default, the copy in the ML bucket)
Writes: <out>/train.jsonl, val.jsonl, test.jsonl and manifest.json

The Vertex AI pipeline (src/pipeline/) runs it with one argument: --out gs://.../training-data/<snapshot>/
"""

import argparse
import logging
import os
from datetime import UTC, datetime
from pathlib import Path

from metadata import ArxivApi, fetch_metadata
from profiles import LOCATION, MODEL, PROMPT_VERSION, TEMPERATURE, gemini_client, write_profiles
from ratings import load_ratings
from snapshot import ensure_new, sha256, snapshot_rows, write_snapshot
from splits import CUTOFF, EVAL_MIN_UP, PROFILE_SIZE, check, sample, split

log = logging.getLogger("prepare_data")

# The raw dataset, copied once into the ML bucket (ADR 0022). CC BY-NC-ND: never commit it.
BUCKET_RATINGS = "gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv"
# Titles and abstracts from arXiv and Gemini's profiles, kept between runs (ADR 0024).
BUCKET_CACHE = "gs://rumi-ac215-ml/scholar_inbox/cache/"
METADATA_CACHE, PROFILES_CACHE = "metadata.jsonl", "profiles.jsonl"  # files in that folder
DATASET = "https://github.com/avg-dev/scholar_inbox_datasets"
# SHA-256 of rated_papers.csv -> the dataset repo's commit it came from (see SOURCE.txt).
DATASET_COMMITS = {
    "e744b295d40dd5fc06b7c56ba8b2735d7c8444d79bb4106e0c7cb9d347eb7701": "92b0fac32110b1243081476f69607cf51aa71ad4",
}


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
        help="folder of cached arXiv titles and abstracts and Gemini profiles; outside Vertex, a local folder",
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
    ensure_new(out)  # a snapshot is never overwritten; fail before doing any work
    log.info("ratings %s -> snapshot %s", ratings_file, out)
    ratings, stats = load_ratings(ratings_file)
    when = ratings["rated_at"]
    log.info("loaded ratings: %s, rated %s to %s", stats, when.min(), when.max())

    profiles, rows = split(ratings)
    if args.sample is not None:
        profiles, rows = sample(profiles, rows, args.sample, args.sample)
    check(profiles, rows)  # stops the run if a leakage rule is broken
    split_counts = {
        name: {
            "users": int(part["user_id"].nunique()),
            "rows": len(part),
            "up_rows": int(part["label"].sum()),
        }
        for name, part in rows.groupby("split")
    }
    log.info("splits: %s", split_counts)

    # Calls to arXiv and Gemini happen only where their settings are given (a laptop's .env).
    # On Vertex there are none, so the step reads the caches only and stops if they lack
    # anything: a pipeline run never spends money or depends on arXiv.
    # arXiv asks for a contact address in the User-Agent.
    email = os.environ.get("ARXIV_CONTACT_EMAIL")
    api = ArxivApi(email) if email else None
    try:
        ids = sorted(set(profiles["arxiv_id"]) | set(rows["arxiv_id"]))
        papers, paper_stats = fetch_metadata(ids, local(args.cache) / METADATA_CACHE, api)
    finally:
        if api:
            api.close()
    log.info("titles and abstracts: %s", paper_stats)
    unknown = [i for i, paper in papers.items() if paper is None]
    if unknown:  # none expected; stop and decide rather than drop rows silently
        raise SystemExit(f"{len(unknown)} papers unknown to arXiv, e.g. {unknown[:5]}")

    # Gemini writes one profile per user; the key comes from the environment, as for /context-search.
    key_file = os.environ.get("LLM_KEY_FILE", "/secrets/llm-service-account.json")
    client = gemini_client(key_file) if Path(key_file).exists() else None
    texts, profile_stats = write_profiles(
        profiles, papers, local(args.cache) / PROFILES_CACHE, client
    )
    log.info("profiles: %s", profile_stats)
    if set(texts) != set(rows["user_id"]):
        raise SystemExit("every user with rows needs a profile")

    ratings_sha256 = sha256(ratings_file)
    manifest = write_snapshot(
        out,
        snapshot_rows(rows, texts, papers),
        {
            "snapshot": out.name,
            "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
            # The git commit the image was built from (Docker build argument), or set by hand.
            "code_commit": os.environ.get("GIT_COMMIT", "unknown"),
            "source": {
                "dataset": DATASET,
                "commit": DATASET_COMMITS.get(ratings_sha256, "unknown"),
                "file": args.ratings,
                "sha256": ratings_sha256,
            },
            # The caches as this run left them: with the source and params, they fix every row.
            "caches": {
                "folder": args.cache,
                **{
                    name: sha256(local(args.cache) / name)
                    for name in (METADATA_CACHE, PROFILES_CACHE)
                },
            },
            "params": {
                "cutoff": CUTOFF.date().isoformat(),
                "eval_min_up": EVAL_MIN_UP,
                "profile_size": PROFILE_SIZE,
                "sample": args.sample,
            },
            "cleaning": stats,
            "splits": split_counts,
            "papers": paper_stats,
            "profiles": {
                "model": MODEL,
                "location": LOCATION,
                "prompt_version": PROMPT_VERSION,
                "temperature": TEMPERATURE,
                **profile_stats,
            },
        },
    )
    log.info("wrote %s: %s", out, {name: f["rows"] for name, f in manifest["files"].items()})


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # httpx (arXiv) and httpx2 (google-genai's client) log every request, the arXiv ones with
    # 100 paper ids each; keep only their warnings.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    main()
