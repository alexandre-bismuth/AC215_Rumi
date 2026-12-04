# train

Fine-tunes Qwen3-Embedding-0.6B so that a researcher's profile text lands close to the papers they liked and far from the ones they rejected (`train.py`), then measures whether it ranks held-out researchers' papers better than the base model (`evaluate.py`). They are the `train` and `evaluate` steps of the training pipeline ([`src/pipeline/`](../pipeline/)), run on Vertex AI with one L4 GPU each, from the same image.

## Training (`train.py`)

1. **Reads** `train.jsonl` and `val.jsonl` from a training-data snapshot: one row per (user, paper, rating), with the user's profile text and the paper's title and abstract.
2. **Builds triplets:** for each 👍, (profile, liked paper, one of the same user's 👎). A 👎 is a "hard negative": a paper close enough to be shown to that user, and still rejected. Users with no 👎 are skipped and counted.
3. **Trains** with `MultipleNegativesRankingLoss` (InfoNCE): the liked paper must score higher than the disliked one and than every other paper in the batch. Batches never hold two rows of the same user, which would otherwise teach the model that the user's own liked paper is wrong.
   - **At most 32 👍 per user** (8 in validation), picked at random with the seed. Without a cap, a user with hundreds of 👍 ends up alone in tiny batches at the end of the epoch, and dominates training while evaluation weighs every user equally.
   - **Compared** (see [Results](#results)): `--per-user` 16, 32 or 64, or no cap with each 👍 weighted by n^(power − 1) (`--user-weight-power` 0: every user counts the same; 0.5: square-root, as multilingual models weigh languages).
4. **Writes** `<out>/model/` (sentence-transformers format, bfloat16 like the base model) and `<out>/manifest.json`: data snapshot, base model and revision, settings, losses, GPU, W&B link, code commit.
5. **Checkpoints** every quarter of the run: saved on local disk, then copied to `<out>/checkpoints/` (~7 GB with the optimizer's state). If the job fails, the pipeline runs it once more, and it resumes from there, with the same W&B run. They are deleted once the model is saved.

The profile gets an instruction, as Qwen3-Embedding expects for queries: `Instruct: Given a researcher's profile, retrieve papers they would want to read`. It is saved with the model as the `profile` prompt.

| Setting | Why |
|---|---|
| float32 weights, bfloat16 math on the GPU | Mixed precision: fast on the L4, stable updates |
| Gradient checkpointing on the GPU | Recomputes activations instead of storing them, so batches of 32 long texts fit in 24 GB |
| 512 tokens | Same limit as `embed` |
| Learning rate warmup over 10% of steps | Avoids large early updates that undo the pretraining |

## Evaluation (`evaluate.py`)

Uses `val.jsonl` and `test.jsonl`: researchers who never trained, with the papers they rated after the ones their profile was written from. For each of them, every system orders the same candidates (their rated papers), and **NDCG@5 and @10** score the order: each 👍 in the top k counts, less the lower it sits (1 / log2(rank + 1)), divided by the best possible score. 1 means every 👍 came first. Researchers without both a 👍 and a 👎 are left out (every order would score the same).

| System | What it is |
|---|---|
| `random` | The average of 100 random orders. Researchers rate mostly papers they were already shown, so many candidates are 👍 and even this scores high: it is the floor to beat |
| `bm25` | Keyword match (BM25) between the profile and each paper's title and abstract |
| `base` | Qwen3-Embedding-0.6B as `embed` serves it today: cosine between the profile and each paper |
| `fine_tuned` | The same, with the trained model |

Every number comes with a **95% interval**: the researchers are resampled with replacement 1,000 times and the mean recomputed each time (a bootstrap). The same resamples are used for every system, so the gain `fine_tuned_minus_base` gets its own interval: if it excludes 0, the gain isn't luck. Everything goes to `metrics.json`, for `test`, `val1` and `val2`, each on all ratings, on fresh papers (on arXiv from the cutoff month on) and per month rated, to see drift.

**Three sets, each with one job.** `val.jsonl`'s researchers are cut in two by a fixed hash of their id: training settings are compared on `val1`, the pipeline's `register` step decides on `val2` whether the chosen model replaces the current one, and `test` is only reported. Picking the best of several runs on a set favours that run's luck on that set, so the decision is made on researchers that took no part in the choice. The results below predate the split: they were chosen on the whole of `val`.

Evaluation only runs the model forward, so the full 0.6B model fits on a laptop (~2.4 GB): `--model base` measures the base model and the baselines alone.

## Results

Five ways of handling users who rate far more than others, each trained once on the full snapshot (4,054 training users, seed 42, one epoch, one L4). In the training data the median user has 17 👍, the top 10% of users hold 43% of them, and one has 948.

| Option | How | Val NDCG@5 | Gain over base [95%] | Gain on fresh papers | Training |
|---|---|---|---|---|---|
| **`cap64`** | ≤64 random 👍 per user | **0.8840** | **+0.0145 [+0.003, +0.027]** | +0.004 [−0.008, +0.017] | 7.1 h |
| `w05` | every 👍 weighs 1/√n | 0.8808 | +0.0113 [−0.001, +0.023] | +0.006 [−0.007, +0.019] | 8.9 h |
| `cap32` | ≤32 per user | 0.8795 | +0.0100 [−0.001, +0.023] | +0.005 [−0.008, +0.018] | 5.7 h |
| `w0` | every 👍 weighs 1/n (each user counts the same) | 0.8781 | +0.0086 [−0.003, +0.020] | +0.000 [−0.013, +0.013] | 9.0 h |
| `cap16` | ≤16 per user | 0.8778 | +0.0083 [−0.004, +0.020] | +0.004 [−0.010, +0.017] | 3.9 h |

Validation: 556 held-out researchers, a median of 20 rated papers each. The base model scores 0.8695 (BM25 0.8125, random 0.7276). Evaluation adds ~0.6 h per run; the five cost about $37 of GPU time.

- **The winner, picked on validation alone: `cap64`**, the only option whose gain stays clearly above 0.
- **On test** (561 other researchers), checked once and only for the winner: base 0.8751, `cap64` 0.8802, gain **+0.0051 [−0.0069, +0.0173]**. On fresh papers (78% of test ratings) the gain is +0.000 [−0.013, +0.014]. By month rated, it's largest just after the cutoff (Sep 2024: +0.015) and around 0 from December, with every interval containing 0.
- **So `cap64` was registered but not promoted:** its test gain isn't clearly above 0, and `embed` keeps serving the base Qwen3-Embedding-0.6B.
- **What we take from it:** the options differ by at most ~0.006 on validation, and the best one's gain doesn't hold on new researchers. How users are weighted isn't what limits fine-tuning; the training data and the profile text are the next things to improve.

**The `cap64` run in W&B** (project `rumi`, run `20261107-190003-42c3ecd-cap64`): 93,075 triplets in 2,909 steps of 32. The training loss falls from 2.45 to about 1.72, and the validation loss, checked every ~730 steps, from 2.67 to 2.25. The learning rate warms up to 2e-5 over the first 10% of steps, then decays linearly to 0.

![Training charts of the cap64 run in W&B: loss, learning rate, gradient norm](../../docs/training-run/wandb-cap64-train.png)
![Validation charts of the cap64 run in W&B: loss and evaluation speed](../../docs/training-run/wandb-cap64-eval.png)

W&B also records how to reproduce the run: the exact command (data snapshot, base model pinned to a revision, every setting), the machine (one NVIDIA L4 on Vertex AI) and the full configuration.

![Overview of the cap64 run in W&B: command, runtime, hardware](../../docs/training-run/wandb-cap64-overview.png)
![Configuration and final metrics of the cap64 run in W&B](../../docs/training-run/wandb-cap64-config.png)

## Past votes in the ranking (`feedback_eval.py`)

The app collects 👍/👎 on every paper. This script tests offline, on the same held-out researchers, whether a user's earlier votes rank their later papers better than their profile alone.

- **Setup:** each researcher's ratings are put in the order they gave them. The first *n* act as their votes so far; only the later papers are ranked, and a voted paper is never ranked. Profile-only is recomputed on exactly those papers.
- **Three rankings:** the profile's vector alone (what `/search` does today); the profile text followed by the liked titles; and the profile's vector moved toward the liked papers and away from the disliked ones, `q + α·mean(liked) − β·mean(disliked)`, normalised (Rocchio's formula from classic search engines).
- **Choice:** *n* ∈ {5, 10, 20}, α ∈ {0.25 … 8}, β ∈ {0 … 2}, picked on validation; test is run once, for the winner. Vectors come from the `embed` service (the model `/search` uses, on its GPU): a laptop CPU takes over an hour per split.
- **Result:** the winner is 10 votes, α = 4, β = 0.5. On test (320 researchers), NDCG@5 rises from 0.857 to **0.891**, a gain of **+0.034 [+0.015, +0.054]** (+0.076 on validation). Ranking only papers rated on a later day than the last vote, as the app would, gives +0.029 [+0.008, +0.050]. For comparison, fine-tuning gained +0.005 on test.
- **Limit:** with α = 4 the votes outweigh the profile, so after a researcher changes topics their old votes would keep pulling toward the old one. The app should count only votes cast since the profile was last saved.

```bash
uv run python feedback_eval.py --data <snapshot dir> --split val --out feedback-val.json
uv run python feedback_eval.py --data <snapshot dir> --split test --feedback 10 --alpha 4 --beta 0.5 \
  --out feedback-test.json            # add --next-day to rank only later days' papers
```

It needs `gcloud auth application-default login` (an account allowed to call `embed`).

## Run

```bash
cd src/train
uv run python train.py --data <snapshot dir> --out <run dir>                 # without W&B
WANDB_API_KEY=... uv run python train.py --data ... --out ... --wandb-project rumi
uv run python evaluate.py --data <snapshot dir> --model <run dir>/model --out <run dir>/metrics.json
uv run pytest
```

Paths can be local folders or `gs://` paths (on Vertex AI, which mounts buckets at `/gcs/`). On Vertex the W&B key comes from Secret Manager (`wandb-api-key`), never from the image.

**On a laptop**, the full model doesn't fit: fine-tuning 0.6B parameters needs ~10 GB (weights, gradients and optimizer state). To test the code on a CPU, use a tiny model, which runs the same code in under a minute:

```bash
uv run python train.py --data <snapshot dir> --out /tmp/run1 --epochs 3 --lr 1e-4 \
  --base-model sentence-transformers-testing/stsb-bert-tiny-safetensors --base-revision main
```

On a synthetic snapshot (40 users, 6 topics, each disliking papers from a neighbouring topic), the validation loss fell from 1.83 to 1.00.

## Tests

Unit tests only (`tests/`), with no network, GPU or model download: a fake model stands in for Qwen3-Embedding, and a fake Secret Manager client for the W&B key. `uv run pytest --cov` reports **84%** of `train.py` and `evaluate.py` (`evaluate.py` 98%, `train.py` 71%).

- **Tested:** building triplets (caps, users without 👎), user weights, the weighted loss against the library's own, the profile instruction on profiles only, NDCG and its baselines, the bootstrap intervals, the fresh-paper and per-month subsets, `evaluate.py` end to end on a tiny snapshot, reading the W&B key, and stopping when no GPU answers.
- **Not tested: `train.py`'s `main`** (the trainer setup, training, saving the model and its manifest). It needs the real model (a 1.2 GB download) and minutes even on a GPU, which CI doesn't have. What checks it instead:
  - every pipeline run on Vertex AI, whose W&B charts and `manifest.json` show the loss falling and the settings used;
  - the tiny-model run above, which runs the same code on a laptop CPU in under a minute.
- **Also not tested:** the `if __name__ == "__main__":` lines of both scripts (logging setup).

## Build and push

```bash
SHA=$(git rev-parse --short HEAD)
IMG=us-east4-docker.pkg.dev/rumi-ac215/rumi/train
docker buildx build --platform linux/amd64 -f src/train/Dockerfile \
  --build-arg GIT_COMMIT=$SHA -t $IMG:$SHA --provenance=false --push src
```

Then run the pipeline with it (`--train-image $IMG:$SHA`, [`src/pipeline/`](../pipeline/README.md#run)), or make it the default in `TRAIN_IMAGE` in [`src/pipeline/pipeline.py`](../pipeline/pipeline.py).
