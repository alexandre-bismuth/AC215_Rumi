# loadtest

A load test of the Rumi API with [Locust](https://locust.io/), and the cost per user per day: the proposal's two metrics, p95 latency and cost.

## Run

Start the app first (`make app` from the repo root; it uses `SIGN_IN=optional`, so no sign-in), then:

```bash
cd src/loadtest
./run.sh                                       # 20 users for 3 min, the whole day, then the report
./run.sh 50 5m http://localhost:9000 search    # 50 users, 5 min, POST /search only
uv run pytest --cov                            # tests of the report and the cost formula
```

`run.sh` runs Locust headless, saves its CSV files in `results/`, then prints the results table and the cost. For Locust's own web page with live charts: `uv run locust -f locustfile.py --host http://localhost:9000`.

**Never point it at the live app without Alexandre's OK:** every search runs on the paid GPU.

## What one simulated user does (`locustfile.py`)

On start, it saves a research profile (one of 5, so searches embed different texts). Then, 1 to 3 s apart, it picks one of these, in these proportions:

| Action | Request | Weight | Tags |
|---|---|---|---|
| Search with its profile | `POST /search` (`{"q", "limit": 10}`) | 3 | `day`, `search` |
| Open the front page | `GET /digest` | 2 | `day` |
| Open one of its papers | `GET /items/{id}` | 2 | `day` |
| Vote on one of its papers | `POST /feedback` | 1 | `day` |

- **Never** `/context-search` or `POST /digest/texts`: both call Gemini, which is paid.
- `POST /search` is the heaviest request: it embeds the profile on `embed`, then searches Postgres. The front page reuses the profile's stored vector, so it doesn't embed.
- With `SIGN_IN=optional`, every simulated user is the development user: they share one profile and one set of votes. The database work per request is the same as for separate users.

## Results

Measured on a local stack, outside Docker:
- Postgres with the example day (112 papers of 2026-10-09, 9,749 chunks);
- `embed` on the **CPU** (base Qwen3-Embedding-0.6B, float32);
- the API with `uv`, `SEARCH_MODE=live`, `SIGN_IN=optional`.

All three, and Locust itself, ran on one cloud machine with **4 vCPUs** and 15 GB of memory.

**CPU numbers aren't GPU numbers.** On the L4, `embed` answers in 0.2–0.7 s warm (41–47 s cold); on this CPU it is much slower, so `/search` here is mostly CPU embedding time.

**The whole day** (`./run.sh 20 3m`, 11/29): 20 users for 3 minutes, 1,311 requests, **0 failed**, 7.3 requests/s.

| Route | Requests | Failed | p50 (ms) | p95 (ms) | p99 (ms) | Requests/s |
|---|---|---|---|---|---|---|
| `POST /search` | 471 | 0 | 1,700 | **3,700** | 4,800 | 2.6 |
| `GET /digest` | 346 | 0 | 97 | **160** | 3,700 | 1.9 |
| `GET /items/{id}` | 322 | 0 | 16 | **32** | 43 | 1.8 |
| `POST /feedback` | 146 | 0 | 7 | **15** | 25 | 0.8 |
| `POST /profile` | 20 | 0 | 29 | 42 | 42 | 0.1 |

**`POST /search` alone** (`./run.sh <users> 2m … search`):

| Users | Requests | Failed | p50 (ms) | p95 (ms) | Requests/s |
|---|---|---|---|---|---|
| 5 | 215 | 0 | 440 | 930 | 1.8 |
| 40 | 352 | 0 | 11,000 | 13,000 | 3.0 |

- **Every route but `/search` stays fast under load:** p95 of 160 ms or less. The front page's p99 (3.7 s) comes from the few that waited behind searches for the CPU.
- **`/search` is limited by the CPU embedding:** one search takes ~0.4 s alone, and the 4 vCPUs top out near 3 searches a second. Past that, requests queue (p95 13 s at 40 users) but none fails.
- **On Cloud Run** the embedding runs on the L4 (0.2–0.7 s warm), `embed` scales to 3 instances, and the API to 1. Measuring there needs Alexandre's OK (paid GPU time).

## Cost per user per day (`cost.py`)

```
cost = API time + frontend time + GPU time + Cloud SQL's daily share + Gemini
```

| Part | Formula |
|---|---|
| API | Σ request seconds × (1 vCPU × $/vCPU-s + 1 GiB × $/GiB-s) + requests × $/request |
| Frontend | Σ page seconds × (1 vCPU × $/vCPU-s + 0.5 GiB × $/GiB-s) + pages × $/request |
| `embed` (GPU) | texts embedded × 0.3 s × $/L4-second |
| Cloud SQL | $9 a month ÷ 30 ÷ users |
| Gemini | 0 in this test; the front page's headlines and summaries are extra |

- **Cloud Run's request-based billing:** a service is billed only while it handles requests. Adding up each request's own time is an upper bound, since requests that overlap on one instance share its time.
- **Request seconds** come from the load test: each route's mean latency × how often a typical day uses it (`report.py`, `TYPICAL_DAY`): 2 front pages, 4 papers, 3 votes, 2 searches.
- **GPU time** is per text, at the L4's warm speed, not this CPU's. Cold starts (41–47 s, also billed) are left out.
- **Prices** (`cost.py`, `Prices`): Cloud SQL is what we're billed (about $9 a month). Cloud Run's per-second prices are Google's list prices for us-east4, checked against [the pricing page](https://cloud.google.com/run/pricing) on 11/29.

For the typical day above, with the latencies measured here (`./run.sh 20 3m`) and 100 users sharing Cloud SQL:

| Part | $ per user per day |
|---|---|
| API | 0.000115 |
| Frontend | 0.000014 |
| `embed` (GPU) | 0.000112 |
| Cloud SQL | 0.003000 |
| Gemini | 0 (not in this test) |
| **Total** | **≈ $0.0032** (about 10 cents a month) |

- **A floor, not the bill:** GPUs need instance-based billing, so `embed`'s L4, 4 vCPUs and 16 GiB (about $1.05 an hour) are billed while an instance is up, up to 10 minutes after its last request. One instance up all day costs about $25, or $0.25 per user at 100 users. The formula counts only the 0.3 s each text uses.
- **Cloud SQL** costs the same with 1 user or 1,000.
- **The API part is an upper bound:** it uses this CPU's `/search` time (1.9 s on average), most of which is waiting for the CPU embedding; on the GPU a search takes well under a second.

## Code

| File | What it does |
|---|---|
| `locustfile.py` | The simulated user |
| `run.sh` | One command: Locust headless, then the report |
| `report.py` | The results table from Locust's CSV, and the typical day's cost |
| `cost.py` | The cost formula and its prices |
| `tests/unit/` | The cost formula, and the report on a saved CSV (the scenario itself needs a running API) |
