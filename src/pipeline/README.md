# pipeline

The training pipeline, run on **Vertex AI Pipelines**: prepare the data, fine-tune the embedding model, evaluate it, and keep it only if it beats the current one. Each step reads and writes the bucket `gs://rumi-ac215-ml`.

| Step | Writes |
|---|---|
| `prepare-data` | `training-data/<snapshot>/`: train, validation and test sets |
| `train` (1 L4 GPU) | `models/<run_id>/`: the fine-tuned model |
| `evaluate` | `models/<run_id>/metrics.json`: NDCG@5 and @10 |
| `register` | `models/<run_id>/decision.json`: whether the model became the champion, and why |

**Choosing the model** ([`register.py`](register.py)), on **`val2`**, one half of the validation researchers. A model becomes the **champion** only if:
- its `val2` NDCG@5 gain over the base model is clearly above 0 (the whole 95% interval), and
- it beats the current champion's `val2` NDCG@5 on the same snapshot (a tie keeps the champion).

`evaluate` cuts the validation researchers in two, and each set of researchers has one job: `val1` compares training settings with each other, `val2` decides whether the chosen model replaces the current one, and `test` is only reported. The set that picks the best of several runs favours that run's luck, so a different set judges it, and nothing is ever chosen on `test`. The cost: on the full snapshot, 284 researchers decide instead of 556 (`val1` has 272), so intervals are about 1.4 times wider. A gain like our best so far (about +0.01 NDCG@5) won't pass, which is intended: a new model means embedding the whole corpus again.

Every real model is recorded in the **Vertex AI Model Registry** as a version of `rumi-embedder`, with the decision's reason in the description; the champion carries the `champion` alias and is the default version, both set in the same call. A new champion is served by `.github/workflows/promote.yml`, the following night: `embed` with the new model, the corpus embedded again, then one switch; the `served` alias marks the model in use ([`served.py`](served.py), [`embed`'s README](../embed/README.md#serve-a-fine-tuned-model)).

**Status:** all four steps run real code: `prepare-data` from [`src/prepare_data/`](../prepare_data/), `train` and `evaluate` from [`src/train/`](../train/) (one image for both), and `register` here. The pipeline runs the code inside the images, not your checkout: a change in `src/train` or `src/prepare_data` reaches a run only through a new image, tagged with its commit. `TRAIN_IMAGE` and `PREPARE_IMAGE` in [`pipeline.py`](pipeline.py) are the defaults; `--train-image` and `--prepare-image` pick others for one run.

## Automatic runs

A push to `main` that changes the training code or data starts a run by itself, through the **ML pipeline** workflow ([`ml-pipeline.yml`](../../.github/workflows/ml-pipeline.yml)), once CI passes. It builds the `train` image (and `prepare-data`'s, when that step runs) from the commit, tagged with it, then submits the pipeline with flex-start and stops; the run continues on Vertex AI, and the job summary links to it.

| The push changes | The run |
|---|---|
| `src/prepare_data/` | a new snapshot from this code, then train on it |
| `training-data/<snapshot>.dvc` (a new snapshot, versioned with DVC) | train on that snapshot |
| `src/train/` only | train on the 200-user snapshot (`SNAPSHOT` in [`trigger.py`](trigger.py)) |

- **Nothing starts** for docs (`*.md`) or tests, or with `[skip train]` in the commit message.
- **By hand:** Actions > ML pipeline > Run workflow, with a snapshot name (empty: a new snapshot).
- **Then `register` decides** (above): a rejected model is recorded and changes nothing.
- **Why the 200-user snapshot** for code changes: about 30 minutes of L4 (under $1), against about 8 hours (about $8) for the full one.

## Run

Needs both logins: `gcloud auth application-default login` (the Python SDK submits the run) and `gcloud auth login` (`pipeline.py` asks the `gcloud` CLI which image `embed` serves, which the Model Registry records).

```bash
cd src/pipeline
uv run python pipeline.py --run                        # all four steps
uv run python pipeline.py --run --snapshot <snapshot>  # reuse existing data, skip prepare-data
uv run python pipeline.py --run --no-gpu               # train on CPU (quick test)
uv run python pipeline.py --run --flex-start           # wait up to a day for an L4
uv run python pipeline.py --run --region us-east4      # our other L4 region
uv run python pipeline.py --run --train-image <registry>/train:<commit>  # train and evaluate's image
```

Build an image from your commit first, as in [`src/train/`](../train/README.md#build-and-push); for `prepare-data`, the same command with `-f src/prepare_data/Dockerfile` and `rumi/prepare-data`.

Follow a run in the console under **Vertex AI > Pipelines** (us-central1 by default: us-east4 rarely has a free L4).

Without `--flex-start`, a GPU step fails if no L4 frees up within ~30 minutes. With it, Vertex waits up to a day; it needs the preemptible L4 quota.

**Comparing training settings.** Run each option without registering, pick the best on `val1`, then register that one alone: `register` judges it on `val2`, which played no part in choosing it.

```bash
uv run python pipeline.py --run --snapshot <snapshot> --no-register --label cap64 --per-user 64
uv run python pipeline.py --run --snapshot <snapshot> --no-register --label w05 --per-user 0 --user-weight-power 0.5
uv run python pipeline.py --run --snapshot <snapshot> --register <run_id>   # the winner only
```

`--per-user` caps each user's 👍 (0: no cap) and `--user-weight-power` weighs each 👍 by n^(power − 1); [`src/train/`](../train/README.md#results) explains both and has the results.

## Test

```bash
uv run pytest
```
