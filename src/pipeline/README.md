# pipeline

The training pipeline, run on **Vertex AI Pipelines**: prepare the data, fine-tune the embedding model, evaluate it, and keep it only if it beats the current one. Each step reads and writes the bucket `gs://rumi-ac215-ml`.

| Step | Writes |
|---|---|
| `prepare-data` | `training-data/<snapshot>/`: train, validation and test sets |
| `train` (1 L4 GPU) | `models/<run_id>/`: the fine-tuned model |
| `evaluate` | `models/<run_id>/metrics.json`: NDCG@5 and @10 |
| `register` | `models/<run_id>/decision.json`: whether the model became the champion, and why |

**Choosing the model** ([`register.py`](register.py)). A model becomes the **champion** only if:
- its NDCG@5 gain over the base model is clearly above 0 (the whole 95% interval), and
- it scores at least as well as the current champion on the same test users.

Every real model is recorded in the **Vertex AI Model Registry** as a version of `rumi-embedder`; the champion carries the `champion` alias. Nothing is deployed automatically: `embed` switches models by hand.

**Status:** `train` and `evaluate` run the real code ([`src/train/`](../train/), one image for both), and `register` is real. `prepare-data` is still a placeholder ([`placeholder.py`](placeholder.py)) that takes the real arguments and writes small fake files; until it is real, run with `--snapshot` on an existing data set. A step is plugged in by setting its image in `IMAGES` in [`pipeline.py`](pipeline.py).

## Run

Needs `gcloud auth application-default login`.

```bash
cd src/pipeline
uv run python pipeline.py --run                        # all three steps
uv run python pipeline.py --run --snapshot <snapshot>  # reuse existing data, skip prepare-data
uv run python pipeline.py --run --no-gpu               # train on CPU (quick test)
uv run python pipeline.py --run --flex-start           # wait up to a day for an L4
uv run python pipeline.py --run --region us-east4      # our other L4 region
```

Follow a run in the console under **Vertex AI > Pipelines** (us-central1). Runs go there because us-east4 had no free L4 (ADR 0027).

Without `--flex-start`, a GPU step fails if no L4 frees up within ~30 minutes. With it, Vertex waits up to a day; it needs the preemptible L4 quota.

## Test

```bash
uv run pytest
```
