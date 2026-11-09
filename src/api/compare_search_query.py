"""Compare four ways for /search to build its query, on held-out Scholar Inbox users.

Two choices, crossed:
- fusion: hybrid (vector + keyword, fused with RRF, as served) or vector only;
- instruction before the profile: Qwen3's default query instruction (as served) or the one
  training uses (train.PROFILE_PROMPT), sent to embed as plain text in front of the profile.
Each user's candidates are the papers they rated, as in evaluate. They are loaded into a scratch
schema exactly as compare_retrieval loads them, and /search's own SQL ranks them. NDCG@5 and @10
score each ranking; each variant's gain over the served one has a paired bootstrap interval.

Run outside Docker, with the database up, from src/api (no Gemini needed):
    DATABASE_URL=postgresql://rumi@localhost:5432/rumi \\
    POSTGRES_PASSWORD_FILE=../../../secrets/postgres_password \\
    GOOGLE_APPLICATION_CREDENTIALS=../../../secrets/embed-invoker.json \\
    EMBED_URL=https://embed-924630456969.us-east4.run.app \\
    uv run python compare_search_query.py --data <snapshot>/val.jsonl --out search-query.json

Writes no profile or paper text: only ids, labels and ranks.
"""

import argparse
import json
import logging
import random
from urllib.parse import quote

import compare_retrieval as cr
import httpx
import search

log = logging.getLogger("compare_search_query")

SCHEMA_NAME = "compare_search_query"  # its own scratch schema: compare_retrieval may run too
# Copied from src/train/train.py (the API image doesn't include train).
PROFILE_PROMPT = (
    "Instruct: Given a researcher's profile, retrieve papers they would want to read\nQuery: "
)
# /search's vector half alone: its `vector` CTE, without the keyword search and the fusion.
VECTOR_SQL = """
SELECT item_id FROM chunks
ORDER BY embedding <=> %(vector)s::vector, chunk_id
LIMIT %(candidates)s
"""
VARIANTS = ("hybrid_qwen", "vector_qwen", "hybrid_profile", "vector_profile")
GAINS = {  # name: (variant, minus variant)
    "vector_qwen_minus_served": ("vector_qwen", "hybrid_qwen"),
    "hybrid_profile_minus_served": ("hybrid_profile", "hybrid_qwen"),
    "vector_profile_minus_served": ("vector_profile", "hybrid_qwen"),
    "prompt_effect_vector_only": ("vector_profile", "vector_qwen"),
    "keyword_effect_profile_prompt": ("hybrid_profile", "vector_profile"),
}


def read_users(path: str) -> list[dict]:
    """Each user's profile and rated papers (1 = 👍, 0 = 👎), as compare_retrieval loads them.
    Users need a 👍 and a 👎, as in evaluate."""
    users: dict[str, dict] = {}
    with open(path) as f:
        for line in f:
            row = json.loads(line)
            user = users.setdefault(row["profile_id"], {"profile_id": row["profile_id"],
                                                        "profile": row["profile_text"],
                                                        "papers": {}})  # fmt: skip
            user["papers"][row["item_id"]] = {"title": row["title"], "abstract": row["abstract"],
                                              "label": row["label"]}  # fmt: skip
    return [u for u in users.values() if 0 < sum(p["label"] for p in u["papers"].values())
            < len(u["papers"])]  # fmt: skip


def embed(texts: list[str], kind: str) -> list[list[float]]:
    """Vectors from the embed service, in batches as index sends them."""
    vectors = []
    for start in range(0, len(texts), cr.EMBED_BATCH):
        response = httpx.post(
            f"{search.EMBED_URL}/embed",
            json={"texts": texts[start : start + cr.EMBED_BATCH], "kind": kind},
            headers={"Authorization": f"Bearer {search.embed_token()}"},
            timeout=search.EMBED_TIMEOUT,
        )
        vectors += response.raise_for_status().json()["vectors"]
        log.info("embedded %d of %d texts (%s)", len(vectors), len(texts), kind)
    return vectors


def rank(conn, user: dict, vector: list[float], hybrid: bool) -> list[str]:
    """The papers /search returns for this user's profile, best first."""
    params = {"vector": str(vector), "text": user["profile"], "day": None,
              "candidates": search.CANDIDATES, "rrf_k": search.RRF_K,
              "limit": search.CANDIDATES}  # fmt: skip
    return [row["item_id"] for row in conn.execute(search.SQL if hybrid else VECTOR_SQL, params)]


def score(users: list[dict], seed: int) -> dict:
    """NDCG per variant and gain, mean over users with a 95% paired bootstrap interval."""
    rng = random.Random(seed)
    resamples = [[rng.randrange(len(users)) for _ in users] for _ in range(cr.BOOTSTRAP)]
    metrics = {}
    for k in cr.CUTOFFS:
        per_user = {"random": [], **{v: [] for v in VARIANTS}}
        for user in users:
            labels = {i: p["label"] for i, p in user["papers"].items()}
            per_user["random"].append(cr.random_ndcg(labels, k, rng))
            for v in VARIANTS:
                per_user[v].append(cr.ndcg(user["ranked"][v], labels, k))
        for name, (a, b) in GAINS.items():
            per_user[name] = [x - y for x, y in zip(per_user[a], per_user[b], strict=True)]
        metrics[f"ndcg@{k}"] = {name: cr.summary(v, resamples) for name, v in per_user.items()}
    return metrics


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="val.jsonl of a snapshot")
    parser.add_argument("--out", required=True, help="the JSON file to write")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    users = read_users(args.data)
    papers = {i: p for user in users for i, p in user["papers"].items()}
    ids = sorted(papers)
    log.info("%d users, %d papers", len(users), len(ids))
    texts = [f"{papers[i]['title']}\n{papers[i]['abstract']}" for i in ids]  # as index embeds
    vectors = dict(zip(ids, embed(texts, "document"), strict=True))
    profiles = [u["profile"] for u in users]
    queries = {
        "qwen": embed(profiles, "query"),  # Qwen3's instruction, added by embed
        "profile": embed([PROFILE_PROMPT + p for p in profiles], "document"),  # no other prompt
    }

    search.DATABASE_URL += "?options=" + quote(f"-c search_path={SCHEMA_NAME},public")
    with search.connect() as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        schema = cr.SCHEMA.replace(cr.SCHEMA_NAME, SCHEMA_NAME)
        conn.execute(schema.replace("%(dimensions)s", str(len(vectors[ids[0]]))))
        for n, user in enumerate(users):
            cr.load_user(conn, user, vectors)
            user["ranked"] = {
                f"{fusion}_{prompt}": rank(conn, user, queries[prompt][n], fusion == "hybrid")
                for fusion in ("hybrid", "vector")
                for prompt in ("qwen", "profile")
            }
        conn.execute(f"DROP SCHEMA {SCHEMA_NAME} CASCADE")

    result = {
        "data": args.data,
        "seed": args.seed,
        "users": len(users),
        "papers": len(ids),
        "metrics": score(users, args.seed),
        "per_user": [
            {
                "profile_id": u["profile_id"],
                "rated": len(u["papers"]),
                "likes": sum(p["label"] for p in u["papers"].values()),
                "ranked": u["ranked"],
            }
            for u in users
        ],
    }
    with open(args.out, "w") as f:
        json.dump(result, f, indent=2)
        f.write("\n")
    for name, value in result["metrics"].items():
        print(name, {system: (v["mean"], v["ci95"]) for system, v in value.items()})
    log.info("wrote %s", args.out)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    main()
