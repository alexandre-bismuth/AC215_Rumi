"""Compare /search, /context-search and agentic grep search on held-out Scholar Inbox users.

Each test user has a profile (text written from papers they liked earlier) and later papers they
rated 👍 or 👎. For each user, both approaches get the same job the daily digest gives them:
"here is the researcher's profile, here are the candidate papers, which come first?"
- The candidates are loaded into a scratch schema of Postgres, one user at a time, exactly as
  index loads a day: one row per paper in `items`, and one chunk per paper in `chunks` (its
  abstract, embedded by the embed service with the title in front).
- /search and /context-search then run unchanged, with the profile as the query. They see only
  that user's papers, as they would see only one day's.
- --systems picks the approaches: /search always (the baseline), and /context-search, grep_search
  (an LLM that searches the papers with grep, ADR 0034), or both.
NDCG@5 and @10 score each ranking: high when the 👍 papers come first. Only what an approach
returns counts, as only that reaches the digest.

Pool size (--pool N): every user gets exactly N candidates, to see how each approach
holds up as the day grows. /context-search reads every candidate's abstract, so its cost and
difficulty grow with N; /search's don't.
- A user with more rated papers than N keeps N of them, at random, with both labels.
- A user with fewer gets papers they never rated, from the same file, scored as 👎: Scholar Inbox
  showed users papers it expected them to like, so other papers are the rest of the day.
- Pools are nested: a user's 25 papers are among their 50, and so on, so sizes differ only by
  the papers added. Every user fills from the same shuffled list, as everyone sees the same day.
- Each NDCG is also reported "rated only": the papers the user never rated are removed from the
  ranking before scoring, to show how much the 👎 assumption matters.

Differences from production, the same for both approaches:
- Scholar Inbox gives titles and abstracts, not full text, so each paper is one chunk and
  /context-search's outlines are empty: it judges from abstracts alone.

Also measured: latency per request and Gemini's cost per request (one request per user per day,
for the digest). /search pays no per-request API cost: one profile embedding on the shared GPU.

Run outside Docker, with the database up (make run, or docker compose up -d db), from src/api:
    set -a; source ../../.env; set +a
    DATABASE_URL=postgresql://rumi@localhost:5432/rumi \\
    POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password \\
    LLM_KEY_FILE=../../../secrets/llm-service-account.json \\
    EMBED_URL=https://embed-924630456969.us-east4.run.app \\
    uv run python compare_retrieval.py --data <snapshot>/test.jsonl --out compare.json --users 20

One run per pool size, e.g. for N in 25 50 100: ... --pool $N --out compare-$N.json

After a change that only affects /search (e.g. embed serving a new model), add
--reuse compare.json to keep that run's /context-search results: no Gemini calls, ~2 minutes.

With grep search: --systems search,context_search,grep_search; past ~4,000 papers, where
/context-search no longer fits, --systems search,grep_search.

Writes no profile or paper text: only ids, labels, ranks, times and token counts.
"""

import argparse
import itertools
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
import grep_search
import httpx
import search

log = logging.getLogger("compare")

SCHEMA_NAME = "compare_retrieval"  # dropped and recreated on every run; never the real tables
POOL = 112  # candidates per user by default: one day of cs.CL papers on 10/09
SEARCH_LIMIT = search.CANDIDATES  # /search's maximum: 50 chunks, here 50 papers
CONTEXT_LIMIT = 10  # /context-search's maximum
EMBED_BATCH = 256  # texts per embed request, as index sends them
CUTOFFS = (5, 10)
RANDOM_ROUNDS = 100  # shuffles averaged per user for the random baseline
BOOTSTRAP = 1000
SYSTEMS = ("search", "context_search")  # the default --systems
LLMS = {"context_search": context_search, "grep_search": grep_search}  # module: its function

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
    details      jsonb,
    kind         text NOT NULL DEFAULT 'paper'  -- /search's today is the newest day with papers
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


def read_users(path: str, pool: int, seed: int) -> list[dict]:
    """Each user's profile and exactly `pool` candidate papers, with labels (1 = 👍, 0 = 👎) and
    whether the user rated them.

    Users need a 👍 and a 👎, as in evaluate (with no 👍 there is nothing to find; with no 👎,
    every order is perfect). Their rated papers come first, in a random order that starts with a
    👍 and a 👎 (so no pool loses a label), cut at `pool`; papers they never rated fill the rest.
    The random draws don't depend on `pool`, so a smaller pool is always inside a larger one.
    """
    users: dict[str, dict] = {}
    papers: dict[str, dict] = {}  # every paper in the file: title and abstract
    with open(path) as f:
        for line in f:
            row = json.loads(line)
            user = users.setdefault(
                row["profile_id"],
                {"profile_id": row["profile_id"], "profile": row["profile_text"], "rated": {}},
            )
            user["rated"][row["item_id"]] = row["label"]  # a paper rated twice keeps its last label
            papers[row["item_id"]] = {"title": row["title"], "abstract": row["abstract"]}

    rng = random.Random(seed)
    day = sorted(papers)
    rng.shuffle(day)  # the shared list every pool is filled from
    kept = []
    for user in users.values():
        rated = user.pop("rated")
        likes = sorted(i for i, label in rated.items() if label == 1)
        dislikes = sorted(i for i, label in rated.items() if label == 0)
        if not likes or not dislikes:
            continue
        first = [rng.choice(likes), rng.choice(dislikes)]
        rest = sorted(set(rated) - set(first))
        rng.shuffle(rest)
        own = (first + rest)[:pool]
        others = itertools.islice((i for i in day if i not in rated), pool - len(own))
        user["papers"] = {
            i: {**papers[i], "label": rated.get(i, 0), "rated": i in rated} for i in [*own, *others]
        }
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


def gemini_cost(answer) -> float:
    """What one /context-search or grep_search request cost, in $."""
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
    with conn.cursor() as cur:  # one batch per table: a pool can hold thousands of papers
        cur.executemany(
            "INSERT INTO items VALUES (%s, %s, %s, %s, %s, %s, '{\"authors\": []}')",
            [(item_id, day.date(), paper["title"], paper["abstract"],
              f"https://arxiv.org/abs/{item_id.removeprefix('arxiv:')}", day)
             for item_id, paper in user["papers"].items()],
        )  # fmt: skip
        # No section path: /context-search's outline then says only the abstract is available.
        cur.executemany(
            "INSERT INTO chunks VALUES (%s, %s, 0, '{}', %s, %s)",
            [(f"{item_id}#c0000", item_id, paper["abstract"], str(vectors[item_id]))
             for item_id, paper in user["papers"].items()],
        )  # fmt: skip


def reusable(path: str, args: argparse.Namespace) -> dict[str, dict]:
    """The /context-search records of an earlier run that this run can keep, by user.

    /context-search never uses the embedding model, so its results stay valid when only /search
    changes (e.g. a new model in embed). Kept only if that run picked the same candidates (same
    pool and seed, so the same papers per user) and used the same LLM.
    """
    with open(path) as f:
        previous = json.load(f)
    same = {
        "pool": args.pool,
        "seed": args.seed,
        "llm_model": os.environ.get("LLM_MODEL"),
    }
    for key, value in same.items():
        if previous.get(key) != value:
            raise SystemExit(f"can't reuse {path}: {key} was {previous.get(key)!r}, now {value!r}")
    return {r["profile_id"]: r for r in previous["per_user"] if r["context_search"]}


def ask(name: str, user: dict) -> tuple[object | None, str | None]:
    """One LLM approach on one user's candidates: its answer, or None and the error."""
    for attempt in (1, 2):  # one retry: a network error once failed a request on 10/19
        try:
            return getattr(LLMS[name], name)(user["profile"], limit=CONTEXT_LIMIT), None
        except Exception as error:  # noqa: BLE001 - recorded, and the user is left out
            log.warning("%s: %s failed (attempt %d): %s", user["profile_id"], name, attempt, error)
            failure = str(error)
    return None, failure


def run_user(user: dict, reused: dict | None = None, systems: tuple[str, ...] = SYSTEMS) -> dict:
    """The approaches on one user's candidates (already loaded): rankings, times and cost.
    reused: this user's record from an earlier run, whose /context-search part is kept."""
    record = {"profile_id": user["profile_id"], "candidates": len(user["papers"]),
              "rated": sum(p["rated"] for p in user["papers"].values()),
              "likes": sum(p["label"] for p in user["papers"].values())}  # fmt: skip

    start = time.perf_counter()
    results = search.search(user["profile"], limit=SEARCH_LIMIT)
    record["search"] = {
        "ranked": [r.item_id for r in results],  # one chunk per paper, so no duplicates
        "seconds": round(time.perf_counter() - start, 3),
    }

    for name in (s for s in systems if s in LLMS):
        if name == "context_search" and reused:
            if (reused["candidates"], reused["likes"]) != (record["candidates"], record["likes"]):
                # Rerunning would spend Gemini on what --reuse was meant to keep.
                raise SystemExit(f"{user['profile_id']}: other candidates than the reused run")
            record[name] = reused[name]  # no Gemini call
            continue
        answer, failure = ask(name, user)
        if answer is None:
            record[name] = None
            record[f"{name}_error"] = failure[:300]  # e.g. the pool didn't fit its context
            continue
        record[name] = {
            # /context-search returns papers, grep_search their ids.
            "ranked": [getattr(p, "item_id", p) for p in answer.results],
            "seconds": answer.seconds,
            **{k: getattr(answer, k) for k in ("turns", "papers_opened", "greps", "papers_read")
               if hasattr(answer, k)},
            "input_tokens": answer.input_tokens,
            "cached_tokens": answer.cached_tokens,
            "output_tokens": answer.output_tokens + answer.thinking_tokens,
            "cost": round(gemini_cost(answer), 5),
        }  # fmt: skip
    return record


def score(users: list[dict], records: list[dict], seed: int,
          systems: tuple[str, ...] = SYSTEMS) -> dict:  # fmt: skip
    """NDCG per approach with intervals, the paired gains, latency and cost.

    Scored on the users every LLM approach answered. An approach that answered no one (e.g. the
    pool never fit /context-search's context) is left out, and the rest scored on every user.
    """
    rng = random.Random(seed)
    llms = [s for s in systems if s in LLMS]
    answered = [s for s in llms if any(r.get(s) for r in records)]
    rows = list(zip(users, records, strict=True))
    scored = [(u, r) for u, r in rows if all(r.get(s) for s in answered)]
    compared = ("search", *answered)
    # Each LLM against /search, and grep against /context-search when both ran.
    gains = [(s, "search") for s in answered]
    if {"context_search", "grep_search"} <= set(answered):
        gains.append(("grep_search", "context_search"))
    resamples = [[rng.randrange(len(scored)) for _ in scored] for _ in range(BOOTSTRAP)]
    metrics = {}
    for k in CUTOFFS:
        # "rated_only": the papers the user never rated are taken out of every ranking first,
        # after each is cut to the CONTEXT_LIMIT papers a digest shows: /search returns 50, so
        # without the cut it would get 5 times more chances to reach a rated paper.
        for name, rated_only in ((f"ndcg@{k}", False), (f"ndcg@{k}_rated_only", True)):
            per_user = {system: [] for system in ("random", *compared)}
            for user, record in scored:
                labels = {i: p["label"] for i, p in user["papers"].items()
                          if p["rated"] or not rated_only}  # fmt: skip
                per_user["random"].append(random_ndcg(labels, k, rng))
                for system in compared:
                    ranked = [i for i in record[system]["ranked"][:CONTEXT_LIMIT] if i in labels]
                    per_user[system].append(ndcg(ranked, labels, k))
            metrics[name] = {system: summary(v, resamples) for system, v in per_user.items()}
            for a, b in gains:
                # The gain per user, then its interval: if it excludes 0, the difference isn't luck.
                gain = [x - y for x, y in zip(per_user[a], per_user[b], strict=True)]
                metrics[name][f"{a}_minus_{b}"] = summary(gain, resamples)

    def timing(system: str) -> dict:
        seconds = [r[system]["seconds"] for _, r in scored]
        return {"median": round(statistics.median(seconds), 2),
                "p95": round(percentile(seconds, 95), 2)}  # fmt: skip

    result = {
        "users": len(scored),
        "users_failed": sum(any(not r.get(s) for s in llms) for r in records),
        "metrics": metrics,
        "seconds": {system: timing(system) for system in compared},
    }
    for system in answered:
        costs = [r[system]["cost"] for _, r in scored]
        tokens = [r[system]["input_tokens"] for _, r in scored]
        returned = [len(r[system]["ranked"]) for _, r in scored]
        result[system] = {
            "cost_per_request": {
                "mean": round(statistics.fmean(costs), 4),
                "p95": round(percentile(costs, 95), 4),
            },
            "input_tokens_median": statistics.median(tokens),
            "papers_returned_median": statistics.median(returned),
            "returned_none": sum(n == 0 for n in returned),
        }
    return result


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="test.jsonl (or val.jsonl) of a snapshot")
    parser.add_argument("--out", required=True, help="the JSON file to write")
    parser.add_argument("--users", type=int, default=0, help="a random sample of N users; 0: all")
    parser.add_argument("--pool", type=int, default=POOL, help="candidates per user (at least 2)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--systems", default=",".join(SYSTEMS),
        help=f"comma-separated: search and any of {', '.join(LLMS)}",
    )  # fmt: skip
    parser.add_argument(
        "--reuse", help="an earlier output: keep its /context-search results, rerun the rest"
    )
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    started = datetime.now(UTC)
    if args.pool < 2:
        raise SystemExit("--pool needs at least 2 papers: a 👍 and a 👎")
    systems = tuple(args.systems.split(","))
    if "search" not in systems or not set(systems) <= {"search", *LLMS}:
        raise SystemExit(f"--systems: search and any of {', '.join(LLMS)}, not {args.systems}")
    users = read_users(args.data, args.pool, args.seed)
    if args.users:
        users = sorted(random.Random(args.seed).sample(users, min(args.users, len(users))),
                       key=lambda u: u["profile_id"])  # fmt: skip
    log.info("%d users, %d candidates", len(users), sum(len(u["papers"]) for u in users))

    reused = reusable(args.reuse, args) if args.reuse else {}
    gemini_users = sum(u["profile_id"] not in reused for u in users)
    if "context_search" in systems:
        log.info("/context-search: %d users reused from %s, %d to run",
                 len(users) - gemini_users, args.reuse, gemini_users)  # fmt: skip
        if args.reuse and gemini_users:  # --reuse never calls /context-search
            raise SystemExit(f"{gemini_users} users have no /context-search result in {args.reuse}")
    needs_gemini = "grep_search" in systems or ("context_search" in systems and gemini_users)
    if needs_gemini and (problem := context_search.missing_setup()):
        raise SystemExit(f"{args.systems} needs Gemini: {problem}")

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
            records.append(run_user(user, reused.get(user["profile_id"]), systems))
            log.info("user %d of %d done", n, len(users))
        conn.execute(f"DROP SCHEMA {SCHEMA_NAME} CASCADE")

    result = {
        "started": started.isoformat(),
        "data": args.data,
        "pool": args.pool,
        "seed": args.seed,
        "llm_model": os.environ.get("LLM_MODEL"),
        "llm_thinking": os.environ.get("LLM_THINKING"),
        "systems": list(systems),
        "context_search_reused_from": args.reuse,
        **score(users, records, args.seed, systems),
        "per_user": records,
    }
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)
        f.write("\n")

    for name, value in result["metrics"].items():
        print(name, {system: v["mean"] for system, v in value.items()})
        for gain in (key for key in value if "_minus_" in key):
            print(f"   {gain} interval:", value[gain]["ci95"])
    print("seconds:", result["seconds"])
    for system in (s for s in systems if s in LLMS):
        print(f"{system}:", result.get(system))
    print("failed:", result["users_failed"])
    log.info("wrote %s", args.out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
