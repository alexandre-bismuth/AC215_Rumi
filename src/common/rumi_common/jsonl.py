"""Read and write files of records, one JSON object per line."""

from pathlib import Path

from pydantic import BaseModel


def write_jsonl(path: Path, records: list[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(record.model_dump_json() + "\n")


def read_jsonl(path: Path, model: type[BaseModel]) -> list[BaseModel]:
    # Each line is checked against the model, so a malformed record raises an error.
    with path.open(encoding="utf-8") as f:
        return [model.model_validate_json(line) for line in f]
