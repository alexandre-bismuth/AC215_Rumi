# pipeline

The training pipeline on **Vertex AI Pipelines**: prepare data → train → evaluate. Each step is a container reading and writing `gs://rumi-ac215-ml`, with the paths and arguments fixed in ADR 0022.

| Step | Writes | Image |
|---|---|---|
| `prepare-data` | `training-data/<snapshot>/{train,val,test}.jsonl`, `manifest.json` | placeholder (Rachel's to come) |
| `train` (1 L4) | `models/<run_id>/model/`, `manifest.json` | placeholder (Jackson's `src/train/` to come) |
| `evaluate` | `models/<run_id>/metrics.json` | placeholder (Jackson's to come) |

Until a real image exists, its step runs [`placeholder.py`](placeholder.py) with the same arguments and writes small fake outputs, so the wiring is tested end to end. To plug in a real step, set its image in `IMAGES` in [`pipeline.py`](pipeline.py).

## Run

Needs `gcloud auth application-default login` and the right to act as `rumi-pipeline` (Alexandre grants it).

```bash
cd src/pipeline
uv run python pipeline.py --run                          # new snapshot, then train and evaluate
uv run python pipeline.py --run --snapshot <snapshot>    # reuse a snapshot, skip prepare-data
uv run python pipeline.py --run --no-gpu                 # train on CPU, to test the wiring
uv run python pipeline.py                                # only compile to pipeline.yaml
```

The run ID is the UTC time plus the git commit (`20261102-202500-f60a503`). Hyperparameters: `--epochs`, `--lr`, `--batch-size`. Follow a run in the console under **Vertex AI > Pipelines** (us-east4); logs in [docs/monitoring.md](../../docs/monitoring.md).

**Tested 2026-11-02** with placeholders and `--no-gpu`: the three steps succeeded in 4 minutes and wrote the expected files. The L4 can wait for capacity: on 2026-11-02, `train` waited over 40 minutes for one in us-east4 (nothing is billed while it waits).

Steps run as the service account `rumi-pipeline`: Vertex AI User, log writer, read/write on the bucket, read on the Docker repository.

## Test

```bash
uv run pytest   # compiles the pipeline and checks steps, order, paths and the GPU
```
