import pytest
from pydantic import BaseModel
from rumi_common.files import atomic
from rumi_common.jsonl import read_jsonl, write_jsonl


class Record(BaseModel):
    n: int


def test_a_failed_write_leaves_the_old_file_and_no_temporary_one(data_dir):
    path = data_dir / "derived" / "chunks.jsonl"
    write_jsonl(path, [Record(n=1)])
    with pytest.raises(RuntimeError), atomic(path) as tmp:
        tmp.write_text('{"n": 2}\n{"n": ')  # half a file, then a crash
        raise RuntimeError("killed")
    assert read_jsonl(path, Record) == [Record(n=1)]
    assert [p.name for p in path.parent.iterdir()] == ["chunks.jsonl"]


def test_a_complete_write_replaces_the_file(data_dir):
    path = data_dir / "listing.xml"
    for content in (b"old", b"new"):
        with atomic(path) as tmp:
            tmp.write_bytes(content)
    assert path.read_bytes() == b"new"
