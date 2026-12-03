# my_step

One paragraph: what this step does and why it exists.

## Inputs and outputs

| | Path (under `data/`) | Format |
|---|---|---|
| Reads | `normalized/items/arxiv/<day>.jsonl` | `Item` records |
| Writes | `derived/chunks/arxiv/<day>.jsonl` | `Chunk` records |
| Writes | `manifests/my_step/<run_id>.json` | run manifest |

## Run

```bash
docker compose run --rm --build my_step   # in Docker
cd src/my_step && uv run pytest     # tests
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 uv run python main.py   # outside Docker
```

## Configuration

| Variable | Meaning |
|---|---|
| `RUMI_DAY` | The day to process (`YYYY-MM-DD`), set in `.env` |

## Design choices

- The choices made in this step, each with its reason and what was compared.
