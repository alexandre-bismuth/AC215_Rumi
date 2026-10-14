from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.schemas import Item

NOW = datetime(2026, 10, 9, tzinfo=UTC)


def make_item(**changes) -> Item:
    fields = {
        "item_id": "arxiv:2610.00001",
        "kind": "paper",
        "source": "arxiv",
        "title": "A paper",
        "text": "An abstract.",
        "url": "https://arxiv.org/abs/2610.00001",
        "published_at": NOW,
        "ingested_at": NOW,
        "run_id": "ingest_papers-20261009T000000Z",
    }
    return Item(**(fields | changes))


def test_items_survive_a_round_trip_through_a_file(data_dir):
    items = [make_item(), make_item(item_id="arxiv:2610.00002")]
    write_jsonl(data_dir / "items.jsonl", items)
    assert read_jsonl(data_dir / "items.jsonl", Item) == items


def test_a_misspelled_field_is_an_error():
    with pytest.raises(ValidationError):
        make_item(titel="A paper")


def test_an_item_id_needs_its_source():
    with pytest.raises(ValidationError):
        make_item(item_id="2610.00001")
