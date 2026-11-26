"""feedback_eval: do a researcher's earlier 👍/👎 rank their later papers better than the profile
alone? An offline test on held-out users, before the app's ranking uses its votes.

Reads:  <data>/<split>.jsonl (val or test), one row per (user, paper, rating)
Writes: <out> (JSON): NDCG@5 and @10 of each ranking, with 95% bootstrap intervals, and each
        ranking's gain over the profile alone, per feedback size

    python feedback_eval.py --data <dir> --split val --out feedback-val.json     # the whole grid
    python feedback_eval.py --data <dir> --split test --feedback 10 --alpha 1 --beta 0.5 \
        --out feedback-test.json                                                 # the winner only
    add --next-day to rank only papers rated on a later day than the last vote, as in the app

Each user's ratings are put in the order they were given (rated_at, then item_id). The first n
are the feedback, as if the user had voted n times in the app; only the later papers are ranked.
Three rankings of the same later papers:

  profile  the profile's vector alone: what /search does today
  titles   the profile text followed by the titles of the papers liked in the feedback
  vector   the profile's vector moved toward the liked papers and away from the disliked ones:
           q + alpha * mean(liked) - beta * mean(disliked), normalised (Rocchio's formula)

The vectors come from the embed service (the model /search uses, on its GPU): a laptop's CPU
takes over an hour per split. The size n, alpha and beta are chosen on val; test is run once.
"""

import argparse
import json
import logging
import os
import time
from collections import defaultdict
from datetime import UTC, datetime

import google.auth
import google.oauth2.credentials
import httpx
import numpy as np
from evaluate import CUTOFFS, ndcg, random_ndcg, summary
from google.auth.transport.requests import Request
from google.oauth2 import id_token

from train import local_path, paper_text, read_jsonl

log = logging.getLogger("feedback_eval")

EMBED_URL = "https://embed-924630456969.us-east4.run.app"  # the service /search calls
EMBED_BATCH = 256  # texts per request: the embed service's limit
FEEDBACK_SIZES = (5, 10, 20)  # votes so far: a few days of digests; the median val user has 20
# Weights next to the profile's 1. A first grid (alpha up to 2, beta up to 1) was won at its edge.
ALPHAS = (0.25, 0.5, 1.0, 2.0, 4.0, 8.0)  # the liked papers' mean
BETAS = (0.0, 0.25, 0.5, 1.0, 2.0)  # the disliked papers' mean; 0 ignores the 👎


def split_feedback(rows: list[dict], n: int, next_day: bool = False) -> tuple[list[dict], int]:
    """Each user's first n ratings (the feedback) and the later papers to rank, with their labels.

    A paper in the feedback is never ranked. With next_day, only papers rated on a later day
    than the last vote are ranked, as in the app (votes on earlier digests, a new day's papers);
    otherwise papers rated in the same sitting count too. Users whose papers to rank lack a 👍
    or a 👎 are dropped, as in evaluate. Returns the users and how many were dropped.
    """
    by_profile = defaultdict(list)
    for row in rows:
        by_profile[row["profile_id"]].append(row)
    users = []
    for user_rows in by_profile.values():
        user_rows.sort(key=lambda r: (r["rated_at"], r["item_id"]))  # the order they were rated
        feedback, later = user_rows[:n], user_rows[n:]
        used = {r["item_id"] for r in feedback}
        later = [r for r in later if r["item_id"] not in used]
        if next_day and feedback:
            last_day = feedback[-1]["rated_at"][:10]  # "2024-09-18"
            later = [r for r in later if r["rated_at"][:10] > last_day]
        labels = [r["label"] for r in later]
        if not 0 < sum(labels) < len(labels):
            continue
        users.append(
            {
                "profile": user_rows[0]["profile_text"],
                "liked": [paper_text(r) for r in feedback if r["label"] == 1],
                "disliked": [paper_text(r) for r in feedback if r["label"] == 0],
                "liked_titles": [r["title"] for r in feedback if r["label"] == 1],
                "papers": [paper_text(r) for r in later],
                "labels": labels,
            }
        )
    return users, len(by_profile) - len(users)


def with_titles(profile: str, titles: list[str]) -> str:
    """The profile text with the liked titles after it. Profiles are written in the first person."""
    if not titles:
        return profile
    return profile + "\n\nPapers I liked recently:\n" + "\n".join(titles)


def feedback_vector(
    profile: np.ndarray, liked: np.ndarray, disliked: np.ndarray, alpha: float, beta: float
) -> np.ndarray:
    """q + alpha * mean(liked) - beta * mean(disliked), as a unit vector (so dot product = cosine).
    An empty side adds nothing: with no 👍 and no 👎 in the feedback, it is the profile itself."""
    vector = profile.copy()
    if len(liked):
        vector += alpha * liked.mean(axis=0)
    if len(disliked):
        vector -= beta * disliked.mean(axis=0)
    return vector / np.linalg.norm(vector)


def identity_token(url: str) -> str:
    """An identity token for the embed service, which accepts only callers with the Invoker role:
    a teammate's own login (gcloud auth application-default login) or a service account key."""
    request = Request()
    credentials, _ = google.auth.default()
    if isinstance(credentials, google.oauth2.credentials.Credentials):
        credentials.refresh(request)  # a user login's refresh also returns an identity token
        return credentials.id_token
    return id_token.fetch_id_token(request, url)


def embed(client: httpx.Client, texts: list[str], kind: str) -> np.ndarray:
    """Unit vectors for texts from the embed service, EMBED_BATCH at a time. kind "profile" puts
    the training instruction before each text; "document" (papers) puts none."""
    vectors = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start : start + EMBED_BATCH]
        response = client.post("/embed", json={"texts": batch, "kind": kind})
        vectors.extend(response.raise_for_status().json()["vectors"])
        if start and start % (EMBED_BATCH * 20) == 0:
            log.info("embedded %d of %d %ss", start, len(texts), kind)
    return np.array(vectors, dtype=np.float32).reshape(len(texts), -1)


def compare(users: list[dict], scores: dict, bootstrap: int, rng) -> dict:
    """NDCG of every ranking and its gain over "profile" on the same users, each with a 95%
    interval. The same user resamples serve every ranking, so gains are paired."""
    resamples = rng.integers(0, len(users), size=(bootstrap, len(users)))
    metrics = {}
    for k in CUTOFFS:
        per_user = {"random": np.array([random_ndcg(u["labels"], k, rng) for u in users])}
        for name, system_scores in scores.items():
            per_user[name] = np.array(
                [ndcg(u["labels"], s, k) for u, s in zip(users, system_scores, strict=True)]
            )
        metrics[f"ndcg@{k}"] = {name: summary(v, resamples) for name, v in per_user.items()}
        for name, values in per_user.items():
            if name not in ("random", "profile"):
                gain = values - per_user["profile"]
                metrics[f"ndcg@{k}"][name]["minus_profile"] = summary(gain, resamples)
    return metrics


def score_feedback_size(
    users: list[dict], vectors: dict, titles: np.ndarray, alphas, betas
) -> dict[str, list[list[float]]]:
    """Every ranking's score for every later paper of every user. vectors maps each paper and
    profile text to its vector; titles holds each user's profile-with-titles vector."""
    scores = defaultdict(list)
    for user, titles_vector in zip(users, titles, strict=True):
        papers = np.stack([vectors[p] for p in user["papers"]])
        profile = vectors[user["profile"]]
        liked = np.array([vectors[p] for p in user["liked"]])
        disliked = np.array([vectors[p] for p in user["disliked"]])
        scores["profile"].append((papers @ profile).tolist())
        scores["titles"].append((papers @ titles_vector).tolist())
        for alpha in alphas:
            for beta in betas:
                moved = feedback_vector(profile, liked, disliked, alpha, beta)
                scores[f"vector_a{alpha:g}_b{beta:g}"].append((papers @ moved).tolist())
    return scores


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="training-data snapshot folder")
    parser.add_argument("--split", choices=["val", "test"], default="val")
    parser.add_argument("--out", required=True, help="JSON file to write")
    parser.add_argument("--feedback", type=int, nargs="+", default=list(FEEDBACK_SIZES))
    parser.add_argument("--alpha", type=float, nargs="+", default=list(ALPHAS))
    parser.add_argument("--beta", type=float, nargs="+", default=list(BETAS))
    parser.add_argument("--embed-url", default=os.environ.get("EMBED_URL") or EMBED_URL)
    parser.add_argument("--bootstrap", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--next-day", action="store_true", help="rank only later days' papers")
    return parser.parse_args(argv)


def run(args: argparse.Namespace, client: httpx.Client) -> dict:
    """Embeds the split once, then scores every feedback size and ranking. Returns the results."""
    rng = np.random.default_rng(args.seed)
    rows = read_jsonl(local_path(args.data) / f"{args.split}.jsonl")
    if not rows:
        raise SystemExit(f"no rows in {args.data}/{args.split}.jsonl")

    # Every paper and profile once: the feedback sizes only change which papers play which part.
    papers = sorted({paper_text(r) for r in rows})
    profiles = sorted({r["profile_text"] for r in rows})
    log.info("%s: embedding %d papers and %d profiles", args.split, len(papers), len(profiles))
    vectors = dict(zip(papers, embed(client, papers, "document"), strict=True))
    vectors.update(zip(profiles, embed(client, profiles, "profile"), strict=True))

    sizes = {}
    for n in args.feedback:
        users, dropped = split_feedback(rows, n, args.next_day)
        if not users:
            log.warning("feedback %d: no user left with a 👍 and a 👎 to rank", n)
            continue
        texts = [with_titles(u["profile"], u["liked_titles"]) for u in users]
        titles = embed(client, texts, "profile")
        scores = score_feedback_size(users, vectors, titles, args.alpha, args.beta)
        sizes[str(n)] = {
            "users": len(users),
            "users_dropped": dropped,
            "median_ranked": float(np.median([len(u["labels"]) for u in users])),
            "metrics": compare(users, scores, args.bootstrap, rng),
        }
        at5 = sizes[str(n)]["metrics"]["ndcg@5"]
        best = max((s for s in at5 if "minus_profile" in at5[s]), key=lambda s: at5[s]["mean"])
        log.info(
            "feedback %d (%d users): profile %.4f, titles %.4f, best %s %.4f",
            n, len(users), at5["profile"]["mean"], at5["titles"]["mean"], best, at5[best]["mean"],
        )  # fmt: skip

    # The winner: the largest NDCG@5 gain over the profile alone. Chosen on val, then test runs once.
    winner = max(
        (
            {"feedback": int(n), "ranking": name, **value["minus_profile"]}
            for n, size in sizes.items()
            for name, value in size["metrics"]["ndcg@5"].items()
            if "minus_profile" in value
        ),
        key=lambda w: w["mean"],
        default=None,
    )
    return {"sizes": sizes, "best_gain_at5": winner}


def main() -> None:
    args = parse_args()
    started = datetime.now(UTC)
    start = time.perf_counter()
    headers = {"Authorization": f"Bearer {identity_token(args.embed_url)}"}
    # 600 s: waking the service from zero takes ~45 s, and a request of 256 papers a few more.
    with httpx.Client(base_url=args.embed_url, headers=headers, timeout=600) as client:
        health = client.get("/health").raise_for_status().json()
        results = run(args, client)
    out = local_path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    result = {
        "step": "feedback_eval",
        "started": started.isoformat(),
        "seconds": round(time.perf_counter() - start),
        "git_commit": os.environ.get("GIT_COMMIT", "unknown"),
        "data": args.data,
        "split": args.split,
        "next_day": args.next_day,
        "embed": {"url": args.embed_url, **health},
        "alphas": args.alpha,
        "betas": args.beta,
        "bootstrap": args.bootstrap,
        "seed": args.seed,
        **results,
    }
    out.write_text(json.dumps(result, indent=2) + "\n")
    log.info("best NDCG@5 gain over the profile: %s", results["best_gain_at5"])
    log.info("wrote %s", out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request otherwise
    main()
