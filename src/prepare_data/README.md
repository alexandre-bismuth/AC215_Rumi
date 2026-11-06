# prepare_data

Builds the training-data snapshot for fine-tuning and evaluating the embedding model (ADR 0006, ADR 0022): Scholar Inbox ratings, split by user and by time, with an LLM-written profile per user. It is the first step of the training pipeline on Vertex AI (`src/pipeline/`), followed by train and evaluate.

**Status:** skeleton. It reads its arguments; loading, splitting, profiles and output come next.

## Inputs and outputs

| | Path | Format |
|---|---|---|
| Reads | `gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv` (or `--ratings`) | Scholar Inbox ratings: `arxiv_id, user_id, rating, time` |
| Writes | `<out>/train.jsonl`, `val.jsonl`, `test.jsonl` | one row per (user, paper, rating), format in ADR 0022 |
| Writes | `<out>/manifest.json` | source, user counts per split, profile model and prompt version, code commit |

## Run

```bash
cd src/prepare_data && uv run pytest   # tests
uv run python main.py --ratings <your copy of rated_papers.csv> --out <a local folder>   # outside Vertex
```

On Vertex AI, the pipeline runs the image with `--out gs://rumi-ac215-ml/training-data/<snapshot>/`.

The raw data is CC BY-NC-ND 4.0: keep your copy outside the repo and never commit it ([source](https://github.com/avg-dev/scholar_inbox_datasets)).

## Design choices

- **No `rumi_common`.** This step writes to a GCS snapshot folder with its own manifest (ADR 0022), not under `/data/`, and its rows are not one of the shared schemas. Like `src/pipeline/`, it doesn't need the shared code (ADR 0017: nothing before it's used).
- **`gs://` paths as files.** Vertex AI mounts the bucket at `/gcs/<bucket>/`, so the step reads and writes plain files there instead of using a storage client.
- **`ENTRYPOINT`, not `CMD`, in the Dockerfile.** The pipeline passes only arguments, which are appended to the entrypoint.
