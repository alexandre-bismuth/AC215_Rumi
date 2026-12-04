"""Shared test setup: every test's data folder, and the made-up day of day.py in it. pytest loads
this file automatically."""

import pytest
from day import DAY, NEWS, NOW, chunk, item, paper, write_arxiv, write_news
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.schemas import PostDetails


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def arxiv_day():
    """2 papers, 3 chunks and 2 figures (one with a URL), as process_papers leaves them."""
    write_arxiv([paper("arxiv:2610.13672"), paper("arxiv:2610.13673")],
                [chunk(n) for n in range(3)])  # fmt: skip


@pytest.fixture
def three_sources(arxiv_day):
    """arXiv's day, plus a lab's announcement with 2 chunks and a Hacker News story."""
    write_news([item(NEWS, "announcement")], [chunk(n, NEWS) for n in range(2)])
    story = PostDetails(author="pg", points=42, comments=7, fetched_at=NOW,
                        discussion_url="https://news.ycombinator.com/item?id=1")  # fmt: skip
    write_jsonl(paths.items_file("hn", DAY), [item("hn:1", "post", story)])
