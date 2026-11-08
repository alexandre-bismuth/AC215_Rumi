"""Compare /search and /context-search on held-out Scholar Inbox users.

Each test user has a profile (text written from papers they liked earlier) and later papers they
rated 👍 or 👎. For each user, both approaches get the same job the daily digest gives them:
"here is the researcher's profile, here are the candidate papers, which come first?"
- The candidates are loaded into a scratch schema of Postgres, one user at a time, exactly as
  index loads a day: one row per paper in `items`, and one chunk per paper in `chunks` (its
  abstract, embedded by the embed service with the title in front).
- /search and /context-search then run unchanged, with the profile as the query. They see only
  that user's papers, as they would see only one day's.
NDCG@5 and @10 score each ranking: high when the 👍 papers come first. Only what an approach
returns counts, as only that reaches the digest.

Differences from production, the same for both approaches:
- Scholar Inbox gives titles and abstracts, not full text, so each paper is one chunk and
  /context-search's outlines are empty: it judges from abstracts alone.
- A user's candidates are capped at 112 (one day of cs.CL papers on 10/09; 42 of 561 test users
  have more), picked at random with both labels kept.

Also measured: latency per request and Gemini's cost per request (one request per user per day,
for the digest). /search pays no per-request API cost: one profile embedding on the shared GPU.

Run outside Docker, with the database up (make run, or docker compose up -d db), from src/api:
    set -a; source ../../.env; set +a
    DATABASE_URL=postgresql://rumi@localhost:5432/rumi \\
    POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password \\
    LLM_KEY_FILE=../../../secrets/llm-service-account.json \\
    EMBED_URL=https://embed-924630456969.us-east4.run.app \\
    uv run python compare_retrieval.py --data <snapshot>/test.jsonl --out compare.json --users 20

After a change that only affects /search (e.g. embed serving a new model), add
--reuse compare.json to keep that run's /context-search results: no Gemini calls, ~2 minutes.

Writes no profile or paper text: only ids, labels, ranks, times and token counts.
"""

import argparse
import json
import logging
import math
import os
import random
import statistics
import time
from datetime import UTC, datetime
from urllib.parse import quote

import context_search
import httpx
import search

log = logging.getLogger("compare")

SCHEMA_NAME = "compare_retrieval"  # dropped and recreated on every run; never the real tables
MAX_CANDIDATES = 112  # one day of cs.CL papers on 10/09
SEARCH_LIMIT = search.CANDIDATES  # /search's maximum: 50 chunks, here 50 papers
CONTEXT_LIMIT = 10  # /context-search's maximum
EMBED_BATCH = 256  # texts per embed request, as index sends them
CUTOFFS = (5, 10)
RANDOM_ROUNDS = 100  # shuffles averaged per user for the random baseline
BOOTSTRAP = 1000

# Gemini 3.8 Flash on Vertex AI, $ per 1M tokens (introductory price until 2026-12-31).
# Thinking tokens are billed as output.
PRICE_INPUT, PRICE_CACHED, PRICE_OUTPUT = 0.75, 0.075, 3.75

# The columns /search and /context-search read, as index creates them (index/main.py).
SCHEMA = f"""
DROP SCHEMA IF EXISTS {SCHEMA_NAME} CASCADE;
CREATE SCHEMA {SCHEMA_NAME};
SET search_path = {SCHEMA_NAME}, public;
CREATE TABLE items (
    item_id      text PRIMARY KEY,
    day          date NOT NULL,
    title        text NOT NULL,
    abstract     text NOT NULL,
    url          text NOT NULL,
    published_at timestamptz NOT NULL,
    details      jsonb
);
CREATE TABLE chunks (
    chunk_id     text PRIMARY KEY,
    item_id      text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord          int NOT NULL,
    section_path text[] NOT NULL,
    text         text NOT NULL,
    embedding    vector(%(dimensions)s) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
"""


def read_users(path: str, max_candidates: int, seed: int) -> list[dict]:
    """Each user's profile and candidate papers, with labels (1 = 👍, 0 = 👎).

    Users need a 👍 and a 👎, as in evaluate (with no 👍 there is nothing to find; with no 👎,
    every order is perfect). Users with more candidates than the cap keep a random subset that
    still has both labels.
    """
    users: dict[str, dict] = {}
    with open(path) as f:
        for line in f:
            row = json.loads(line)
            user = users.setdefault(
                row["profile_id"],
                {"profile_id": row["profile_id"], "profile": row["profile_text"], "papers": {}},
            )
            # A paper rated twice keeps its last label.
            user["papers"][row["item_id"]] = {
                "title": row["title"], "abstract": row["abstract"], "label": row["label"]
            }  # fmt: skip

    rng = random.Random(seed)
    kept = []
    for user in users.values():
        ids = sorted(user["papers"])
        if len(ids) > max_candidates:
            likes = [i for i in ids if user["papers"][i]["label"] == 1]
            dislikes = [i for i in ids if user["papers"][i]["label"] == 0]
            # One of each first, so the subset can't lose a label; the rest at random.
            first = [rng.choice(likes), rng.choice(dislikes)] if likes and dislikes else []
            rest = rng.sample([i for i in ids if i not in first], max_candidates - len(first))
            ids = sorted(first + rest)
        user["papers"] = {i: user["papers"][i] for i in ids}
        labels = [p["label"] for p in user["papers"].values()]
        if 0 < sum(labels) < len(labels):
            kept.append(user)
    return kept


def ndcg(ranked: list[str], labels: dict[str, int], k: int) -> float:
    """NDCG@k of a ranking: the 👍 among its first k, each worth less the lower it sits
    (1 / log2(rank + 1)), divided by the best possible value (every 👍 first). Papers the
    approach didn't return earn nothing."""
    dcg = sum(labels[paper] / math.log2(rank + 2) for rank, paper in enumerate(ranked[:k]))
    ideal = sum(1 / math.log2(rank + 2) for rank in range(min(sum(labels.values()), k)))
    return dcg / ideal


def random_ndcg(labels: dict[str, int], k: int, rng: random.Random) -> float:
    """What a random order of every candidate scores on average: the floor to beat."""
    papers = list(labels)
    total = 0.0
    for _ in range(RANDOM_ROUNDS):
        rng.shuffle(papers)
        total += ndcg(papers, labels, k)
    return total / RANDOM_ROUNDS


def gemini_cost(answer: context_search.Answer) -> float:
    """What one /context-search request cost, in $."""
    uncached = answer.input_tokens - answer.cached_tokens
    output = answer.output_tokens + answer.thinking_tokens
    return (
        uncached * PRICE_INPUT + answer.cached_tokens * PRICE_CACHED + output * PRICE_OUTPUT
    ) / 1e6


def summary(values: list[float], resamples: list[list[int]]) -> dict:
    """Mean over users, with a 95% interval: the mean recomputed on resamples of the users
    (drawn with replacement), keeping the middle 95%."""
    means = sorted(statistics.fmean(values[i] for i in sample) for sample in resamples)
    low, high = means[int(0.025 * len(means))], means[int(0.975 * len(means)) - 1]
    return {"mean": round(statistics.fmean(values), 4), "ci95": [round(low, 4), round(high, 4)]}


def percentile(values: list[float], p: float) -> float:
    """The p-th percentile (nearest rank), e.g. p = 95 for p95 latency."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def embed_documents(texts: list[str]) -> list[list[float]]:
    """Vectors for the papers, from the embed service, as index embeds chunks (no prompt)."""
    vectors = []
    for start in range(0, len(texts), EMBED_BATCH):
        response = httpx.post(
            f"{search.EMBED_URL}/embed",
            json={"texts": texts[start : start + EMBED_BATCH], "kind": "document"},
            headers={"Authorization": f"Bearer {search.embed_token()}"},
            timeout=search.EMBED_TIMEOUT,
        )
        vectors += response.raise_for_status().json()["vectors"]
        log.info("embedded %d of %d papers", len(vectors), len(texts))
    return vectors


def load_user(conn, user: dict, vectors: dict[str, list[float]]) -> None:
    """Replace the scratch tables' content with this user's candidates, as one pipeline day."""
    conn.execute("DELETE FROM items")
    day = datetime(2026, 10, 9, tzinfo=UTC)  # any date: every row has the same one
    for item_id, paper in user["papers"].items():
        conn.execute(
            "INSERT INTO items VALUES (%s, %s, %s, %s, %s, %s, '{\"authors\": []}')",
            (item_id, day.date(), paper["title"], paper["abstract"],
             f"https://arxiv.org/abs/{item_id.removeprefix('arxiv:')}", day),
        )  # fmt: skip
        # No section path: /context-search's outline then says only the abstract is available.
        conn.execute(
            "INSERT INTO chunks VALUES (%s, %s, 0, '{}', %s, %s)",
            (f"{item_id}#c0000", item_id, paper["abstract"], str(vectors[item_id])),
        )


def reusable(path: str, args: argparse.Namespace) -> dict[str, dict]:
    """The /context-search records of an earlier run that this run can keep, by user.

    /context-search never uses the embedding model, so its results stay valid when only /search
    changes (e.g. a new model in embed). Kept only if that run picked the same candidates (same
    cap and seed, so the same papers per user) and used the same LLM.
    """
    with open(path) as f:
        previous = json.load(f)
    same = {
        "max_candidates": args.max_candidates,
        "seed": args.seed,
        "llm_model": os.environ.get("LLM_MODEL"),
    }
    for key, value in same.items():
        if previous.get(key) != value:
            raise SystemExit(f"can't reuse {path}: {key} was {previous.get(key)!r}, now {value!r}")
    return {r["profile_id"]: r for r in previous["per_user"] if r["context_search"]}


def run_user(user: dict, reused: dict | None = None) -> dict:
    """Both approaches on one user's candidates (already loaded): rankings, times and cost.
    reused: this user's record from an earlier run, whose /context-search part is kept."""
    record = {"profile_id": user["profile_id"], "candidates": len(user["papers"]),
              "likes": sum(p["label"] for p in user["papers"].values())}  # fmt: skip

    start = time.perf_counter()
    results = search.search(user["profile"], limit=SEARCH_LIMIT)
    record["search"] = {
        "ranked": [r.item_id for r in results],  # one chunk per paper, so no duplicates
        "seconds": round(time.perf_counter() - start, 3),
    }

    if reused and (reused["candidates"], reused["likes"]) == (
        record["candidates"],
        record["likes"],
    ):
        record["context_search"] = reused["context_search"]  # no Gemini call
        return record

    for attempt in (1, 2):  # one retry: a network error once failed a request on 10/19
        try:
            answer = context_search.context_search(user["profile"], limit=CONTEXT_LIMIT)
            break
        except Exception as error:  # noqa: BLE001 - recorded, and the user is left out
            log.warning("%s: context_search failed (attempt %d): %s",
                        user["profile_id"], attempt, error)  # fmt: skip
            answer = None
    if answer is None:
        record["context_search"] = None
        return record
    record["context_search"] = {
        "ranked": [p.item_id for p in answer.results],
        "seconds": answer.seconds,
        "turns": answer.turns,
        "papers_opened": answer.papers_opened,
        "input_tokens": answer.input_tokens,
        "cached_tokens": answer.cached_tokens,
        "output_tokens": answer.output_tokens + answer.thinking_tokens,
        "cost": round(gemini_cost(answer), 5),
    }
    return record


def score(users: list[dict], records: list[dict], seed: int) -> dict:
    """NDCG per approach with intervals, the paired gain, latency and cost."""
    rng = random.Random(seed)
    pairs = [(u, r) for u, r in zip(users, records, strict=True) if r["context_search"]]
    resamples = [[rng.randrange(len(pairs)) for _ in pairs] for _ in range(BOOTSTRAP)]
    metrics = {}
    for k in CUTOFFS:
        per_user = {"random": [], "search": [], "context_search": []}
        for user, record in pairs:
            labels = {i: p["label"] for i, p in user["papers"].items()}
            per_user["random"].append(random_ndcg(labels, k, rng))
            for name in ("search", "context_search"):
                per_user[name].append(ndcg(record[name]["ranked"], labels, k))
        metrics[f"ndcg@{k}"] = {name: summary(v, resamples) for name, v in per_user.items()}
        # The gain per user, then its interval: if it excludes 0, the difference isn't luck.
        gain = [c - s for c, s in zip(per_user["context_search"], per_user["search"], strict=True)]
        metrics[f"ndcg@{k}"]["context_search_minus_search"] = summary(gain, resamples)

    def timing(name: str) -> dict:
        seconds = [r[name]["seconds"] for _, r in pairs]
        return {"median": round(statistics.median(seconds), 2),
                "p95": round(percentile(seconds, 95), 2)}  # fmt: skip

    costs = [r["context_search"]["cost"] for _, r in pairs]
    returned = [len(r["context_search"]["ranked"]) for _, r in pairs]
    return {
        "users": len(pairs),
        "users_failed": len(records) - len(pairs),
        "metrics": metrics,
        "seconds": {"search": timing("search"), "context_search": timing("context_search")},
        "context_search": {
            "cost_per_request": {
                "mean": round(statistics.fmean(costs), 4),
                "p95": round(percentile(costs, 95), 4),
            },
            "papers_returned_median": statistics.median(returned),
            "returned_none": sum(n == 0 for n in returned),
        },
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="test.jsonl (or val.jsonl) of a snapshot")
    parser.add_argument("--out", required=True, help="the JSON file to write")
    parser.add_argument("--users", type=int, default=0, help="a random sample of N users; 0: all")
    parser.add_argument("--max-candidates", type=int, default=MAX_CANDIDATES)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--reuse", help="an earlier output: keep its /context-search results, rerun only /search"
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    started = datetime.now(UTC)
    users = read_users(args.data, args.max_candidates, args.seed)
    if args.users:
        users = sorted(random.Random(args.seed).sample(users, min(args.users, len(users))),
                       key=lambda u: u["profile_id"])  # fmt: skip
    log.info("%d users, %d candidates", len(users), sum(len(u["papers"]) for u in users))

    reused = reusable(args.reuse, args) if args.reuse else {}
    gemini_users = sum(u["profile_id"] not in reused for u in users)
    log.info("/context-search: %d users reused from %s, %d to run", len(users) - gemini_users,
             args.reuse, gemini_users)  # fmt: skip
    if gemini_users and (problem := context_search.missing_setup()):
        raise SystemExit(f"context_search needs Gemini: {problem}")

    # Every paper once, as index would embed it: title in front of the chunk text.
    papers = {i: p for user in users for i, p in user["papers"].items()}
    ids = sorted(papers)
    texts = [f"{papers[i]['title']}\n{papers[i]['abstract']}" for i in ids]
    vectors = dict(zip(ids, embed_documents(texts), strict=True))  # also wakes embed up

    # Both approaches connect through search.connect(): point it at the scratch schema.
    separator = "&" if "?" in search.DATABASE_URL else "?"
    search.DATABASE_URL += f"{separator}options=" + quote(f"-c search_path={SCHEMA_NAME},public")
    with search.connect() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(SCHEMA.replace("%(dimensions)s", str(len(vectors[ids[0]]))))

        records = []
        for n, user in enumerate(users, start=1):
            load_user(conn, user, vectors)
            records.append(run_user(user, reused.get(user["profile_id"])))
            log.info("user %d of %d done", n, len(users))
        conn.execute(f"DROP SCHEMA {SCHEMA_NAME} CASCADE")

    result = {
        "started": started.isoformat(),
        "data": args.data,
        "max_candidates": args.max_candidates,
        "seed": args.seed,
        "llm_model": os.environ.get("LLM_MODEL"),
        "context_search_reused_from": args.reuse,
        **score(users, records, args.seed),
        "per_user": records,
    }
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)
        f.write("\n")

    for name, value in result["metrics"].items():
        print(name, {system: v["mean"] for system, v in value.items()})
        print("   gain interval:", value["context_search_minus_search"]["ci95"])
    print("seconds:", result["seconds"])
    print("context_search:", result["context_search"])
    log.info("wrote %s", args.out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
