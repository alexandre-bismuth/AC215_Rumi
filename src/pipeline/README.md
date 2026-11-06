# pipeline

The training pipeline, run on **Vertex AI Pipelines**: prepare the data, fine-tune the embedding model, evaluate it. Each step is a container that reads and writes the bucket `gs://rumi-ac215-ml`.

| Step | Writes |
|---|---|
| `prepare-data` | `training-data/<snapshot>/`: train, validation and test sets |
| `train` (1 L4 GPU) | `models/<run_id>/`: the fine-tuned model |
| `evaluate` | `models/<run_id>/metrics.json`: NDCG@5 and @10 |

**Status:** `train` and `evaluate` run the real code ([`src/train/`](../train/), one image for both). `prepare-data` is still a placeholder ([`placeholder.py`](placeholder.py)) that takes the real arguments and writes small fake files; until it is real, run with `--snapshot` on an existing data set. A step is plugged in by setting its image in `IMAGES` in [`pipeline.py`](pipeline.py).

## Run

Needs `gcloud auth application-default login`.

```bash
cd src/pipeline
uv run python pipeline.py --run                        # all three steps
uv run python pipeline.py --run --snapshot <snapshot>  # reuse existing data, skip prepare-data
uv run python pipeline.py --run --no-gpu               # train on CPU (quick test)
```

Follow a run in the console under **Vertex AI > Pipelines**. Getting an L4 can take a while: the first run waited ~45 minutes for one (nothing is billed while waiting).

## Test

```bash
uv run pytest
```
