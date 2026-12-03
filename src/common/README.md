# common (`rumi_common`)

Code every service shares, so services agree on what their files contain and where they live. It is a Python package, not a container.

| Module | What it holds |
|---|---|
| `schemas.py` | The records steps exchange: `Item`, `Chunk`, `Figure`, `ItemLink` |
| `paths.py` | Where every file lives in the data folder, and which sources wrote a day. Items, chunks, figures and links are one file per source and day (`derived/chunks/<source>/<day>.jsonl`); an item's figure images sit next to its source's figures files (`derived/figures/arxiv/<id>/`) |
| `jsonl.py` | `write_jsonl` / `read_jsonl`: one record per line |
| `manifest.py` | `Run`: a manifest per step run, recording the files it read and wrote and the code version |
| `links.py` | Which papers a post is about (`link_post`): by URL, by an id in its text, then by title. For any site whose posts discuss papers; `ingest_hn` is the first |
| `days.py` | What a day is: an edition, from the daily run's hour (`RUN_TIME`, 8:00 am Eastern) the day before to that hour on the day (`edition_window`) |

A model is added here only when a second service needs it; until then it stays in the one service that uses it.

## Using it

A service's `pyproject.toml` depends on it (already set in `templates/python-service/`):

```toml
dependencies = ["rumi-common"]

[tool.uv.sources]
rumi-common = { path = "../common", editable = true }
```

A step then looks like this:

```python
run = Run("process_papers", params={"day": day.isoformat()})
run.add_input(paths.items_file("arxiv", day))
items = read_jsonl(paths.items_file("arxiv", day), Item)
chunks = [Chunk(..., run_id=run.run_id) for item in items]
write_jsonl(paths.chunks_file("arxiv", day), chunks)
run.add_output(paths.chunks_file("arxiv", day))
run.save()
```

## Changing it

Every service depends on it, so change it in its own pull request, reviewed by someone else. Bump `SCHEMA_VERSION` if existing data files would no longer load.

Tests: `cd src/common && uv run pytest`.
