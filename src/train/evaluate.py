"""evaluate: how well a model ranks held-out users' papers, against the base model and two simple
baselines. The evaluate step of the training pipeline; same image as train.

Reads:  <data>/test.jsonl: users who never trained, with the papers they rated (👍 and 👎) after
        the ones their profile was written from
Writes: <out> (metrics.json): NDCG@5 and @10 per system with 95% bootstrap intervals, and the
        fine-tuned model's gain over the base model with its own interval

    python evaluate.py --data <dir> --model <run dir>/model/ --out <run dir>/metrics.json
    python evaluate.py --data <dir> --model base --out base.json   # base model and baselines only

For each user, every system orders the same candidate papers: the ones that user rated. NDCG is
high when the 👍 papers come first.
"""

import argparse
import json
import logging
import math
import os
import re
import time
from datetime import UTC, datetime

import numpy as np
import torch
from rank_bm25 import BM25Okapi
from sentence_transformers import SentenceTransformer

from train import MAX_TOKENS, PROFILE_PROMPT, local_path, paper_text, pick_device, read_jsonl

log = logging.getLogger("evaluate")

CUTOFFS = (5, 10)  # NDCG@5: roughly a digest's length; @10: a longer one
RANDOM_ROUNDS = 100  # shuffles averaged per user for the random baseline


def group_users(rows: list[dict]) -> tuple[list[dict], int]:
    """Each user's profile and candidate papers with their labels (1 = 👍, 0 = 👎).

    Only users with at least one 👍 and one 👎 are kept: with no 👍 there is nothing to find,
    and with no 👎 every order is perfect. Returns the users and how many were dropped.
    """
    by_profile = {}
    for row in rows:
        user = by_profile.setdefault(
            row["profile_id"], {"profile": row["profile_text"], "papers": [], "labels": []}
        )
        user["papers"].append(paper_text(row))
        user["labels"].append(row["label"])
    users = [u for u in by_profile.values() if 0 < sum(u["labels"]) < len(u["labels"])]
    return users, len(by_profile) - len(users)


def ndcg(labels: list[int], scores: list[float], k: int) -> float:
    """NDCG@k: the 👍 found in the top k, each worth less the lower it sits (1 / log2(rank + 1)),
    divided by the best possible value (every 👍 first). 1 is perfect."""
    order = sorted(range(len(labels)), key=lambda i: -scores[i])
    dcg = sum(labels[i] / math.log2(rank + 2) for rank, i in enumerate(order[:k]))
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(sum(labels), k)))
    return dcg / ideal


def random_ndcg(labels: list[int], k: int, rng: np.random.Generator) -> float:
    """What a random order scores on average: the floor every system must beat."""
    return float(
        np.mean([ndcg(labels, list(rng.random(len(labels))), k) for _ in range(RANDOM_ROUNDS)])
    )


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def bm25_scores(users: list[dict]) -> list[list[float]]:
    """Keyword baseline: BM25 between the profile and each paper. Word rarity (IDF) is counted
    over every test paper, so a word shared by many papers counts for little."""
    corpus = sorted({paper for user in users for paper in user["papers"]})
    position = {paper: i for i, paper in enumerate(corpus)}
    bm25 = BM25Okapi([words(paper) for paper in corpus])
    scores = []
    for user in users:
        all_scores = bm25.get_scores(words(user["profile"]))
        scores.append([float(all_scores[position[p]]) for p in user["papers"]])
    return scores


def embedding_scores(
    model_path: str, revision: str | None, users: list[dict], batch_size: int, gpu: bool
) -> list[list[float]]:
    """Cosine similarity between each profile (with the training instruction) and each paper."""
    model = SentenceTransformer(
        model_path,
        revision=revision,
        device="cuda" if gpu else "cpu",
        # bfloat16 on the GPU, as embed serves it; float32 on CPU, where bfloat16 is very slow
        model_kwargs={"dtype": torch.bfloat16 if gpu else torch.float32},
    )
    model.max_seq_length = MAX_TOKENS
    corpus = sorted({paper for user in users for paper in user["papers"]})
    position = {paper: i for i, paper in enumerate(corpus)}
    # The base model doesn't know the "profile" prompt, so it is passed as text to both models.
    profiles = model.encode(
        [u["profile"] for u in users],
        prompt=PROFILE_PROMPT,
        batch_size=batch_size,
        normalize_embeddings=True,
    )
    papers = model.encode(corpus, batch_size=batch_size, normalize_embeddings=True)
    scores = []
    for profile, user in zip(profiles, users, strict=True):
        vectors = papers[[position[p] for p in user["papers"]]]
        scores.append((vectors @ profile).tolist())  # unit vectors: dot product = cosine
    return scores


def summary(per_user: np.ndarray, resamples: np.ndarray) -> dict:
    """Mean over users, with a 95% interval: the mean recomputed on 1,000 resamples of the users
    (drawn with replacement), keeping the middle 95%."""
    means = per_user[resamples].mean(axis=1)
    low, high = np.percentile(means, [2.5, 97.5])
    return {
        "mean": round(float(per_user.mean()), 4),
        "ci95": [round(float(low), 4), round(float(high), 4)],
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="training-data snapshot folder")
    parser.add_argument("--model", required=True, help="fine-tuned model folder, or 'base'")
    parser.add_argument("--out", required=True, help="metrics.json to write")
    parser.add_argument("--base-model", default="Qwen/Qwen3-Embedding-0.6B")
    parser.add_argument("--base-revision", default="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3")
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    started = datetime.now(UTC)
    start = time.perf_counter()
    rng = np.random.default_rng(args.seed)

    users, dropped = group_users(read_jsonl(local_path(args.data) / "test.jsonl"))
    if not users:
        raise SystemExit(f"no test user with both a 👍 and a 👎 in {args.data}")
    log.info(
        "%d test users (%d dropped: no 👍 or no 👎), median %d candidates",
        len(users),
        dropped,
        np.median([len(u["labels"]) for u in users]),
    )

    # Every system's score for every candidate of every user.
    scores = {"bm25": bm25_scores(users)}
    gpu = pick_device(args.device) == "cuda"
    scores["base"] = embedding_scores(
        args.base_model, args.base_revision, users, args.batch_size, gpu
    )
    if args.model != "base":
        model = str(local_path(args.model))
        scores["fine_tuned"] = embedding_scores(model, None, users, args.batch_size, gpu)

    # The same user resamples for every system, so their intervals and the gain are comparable.
    resamples = rng.integers(0, len(users), size=(args.bootstrap, len(users)))
    metrics = {}
    for k in CUTOFFS:
        per_user = {"random": np.array([random_ndcg(u["labels"], k, rng) for u in users])}
        for system, system_scores in scores.items():
            per_user[system] = np.array(
                [ndcg(u["labels"], s, k) for u, s in zip(users, system_scores, strict=True)]
            )
        metrics[f"ndcg@{k}"] = {name: summary(v, resamples) for name, v in per_user.items()}
        if "fine_tuned" in per_user:
            # The gain per user, then its interval: if it excludes 0, the gain isn't luck.
            gain = per_user["fine_tuned"] - per_user["base"]
            metrics[f"ndcg@{k}"]["fine_tuned_minus_base"] = summary(gain, resamples)

    for name, value in metrics.items():
        log.info("%s %s", name, {s: v["mean"] for s, v in value.items()})

    out = local_path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "step": "evaluate",
        "started": started.isoformat(),
        "seconds": round(time.perf_counter() - start),
        "git_commit": os.environ.get("GIT_COMMIT", "unknown"),
        "data": args.data,
        "model": args.model,
        "base_model": args.base_model,
        "base_revision": args.base_revision,
        "users": len(users),
        "users_dropped": dropped,
        "median_candidates": float(np.median([len(u["labels"]) for u in users])),
        "bootstrap": args.bootstrap,
        "seed": args.seed,
        "gpu": torch.cuda.get_device_name() if torch.cuda.is_available() else None,
        "metrics": metrics,
    }
    out.write_text(json.dumps(result, indent=2) + "\n")
    log.info("wrote %s", out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    main()
