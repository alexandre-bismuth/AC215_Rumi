"""Write a file whole or not at all: a crash halfway leaves the old file, never half of a new one
(steps skip files that already exist, so a half-written one would never be fetched again)."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def atomic(path: Path) -> Iterator[Path]:
    """A temporary path next to `path` to write to; it replaces `path` once the block succeeds.

    with atomic(page) as tmp:
        tmp.write_bytes(content)
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        yield tmp
        tmp.replace(path)  # a rename: atomic on one file system
    finally:
        tmp.unlink(missing_ok=True)  # left only if the block failed
