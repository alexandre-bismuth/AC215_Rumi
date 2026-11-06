# prepare_data

Builds the training-data snapshot for fine-tuning and evaluating the embedding model (ADR 0006, ADR 0022): Scholar Inbox ratings, split by user and by time, with an LLM-written profile per user. It is the first step of the training pipeline on Vertex AI (`src/pipeline/`), followed by train and evaluate.

**Status:** loads and cleans the ratings. Splitting, titles and abstracts, profiles and the output files come next.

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

- **Cleaning** (`ratings.py`; numbers from the dataset's commit `92b0fac`):
  - every column is read as text, since a file holding only new-style ids would turn `2410.10000` into the number `2410.1`;
  - version suffixes are dropped (none today);
  - rows without a time are dropped (8,783 of 774,092), since they can't be split by time;
  - ids in neither of arXiv's two formats are dropped (1: `1210.5670.pdf`); old-style ids such as `hep-th/9901001` are kept;
  - a repeated (user, paper) pair stops the run instead of being silently deduplicated (none today).
  - Result: 765,308 ratings from 13,348 users on 301,401 papers.
- **No `rumi_common`.** This step writes to a GCS snapshot folder with its own manifest (ADR 0022), not under `/data/`, and its rows are not one of the shared schemas. Like `src/pipeline/`, it doesn't need the shared code (ADR 0017: nothing before it's used).
- **`gs://` paths as files.** Vertex AI mounts the bucket at `/gcs/<bucket>/`, so the step reads and writes plain files there instead of using a storage client.
- **`ENTRYPOINT`, not `CMD`, in the Dockerfile.** The pipeline passes only arguments, which are appended to the entrypoint.
