"""A made-up day for index's tests: arXiv's papers, a lab's announcements (a second source of
items with their own page, no details, chunks and no figures) and Hacker News stories (posts,
which index leaves to load_posts). Used by the unit and the Postgres tests; its fixtures are in
conftest.py."""

from datetime import UTC, date, datetime

from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.schemas import Chunk, Figure, Item, PaperDetails

DAY = date(2026, 10, 9)
NOW = datetime(2026, 10, 9, tzinfo=UTC)
PAPER_DETAILS = PaperDetails(authors=["A. Author"], categories=["cs.CL"], primary_category="cs.CL",
                             version=1, updated_at=NOW, fulltext_format="html", license=None)  # fmt: skip
NEWS = "labnews:our-new-model"


def chunk(n: int, item_id: str = "arxiv:2610.13672") -> Chunk:
    return Chunk(
        chunk_id=f"{item_id}#c{n:04d}",
        item_id=item_id,
        ord=n,
        section_path=["Intro"],
        text=f"text {n}",
        text_for_embedding=f"A title > Intro\ntext {n}",
        n_tokens=3,
        run_id="process_papers-20261013T000000Z",
    )


def item(item_id: str, kind: str = "paper", details=None, **changes) -> Item:
    fields = {"item_id": item_id, "kind": kind, "source": item_id.split(":")[0], "title": "A title",
              "text": "A short text", "url": f"https://example.com/{item_id}", "published_at": NOW,
              "ingested_at": NOW, "details": details, "run_id": "a-source-run"}  # fmt: skip
    return Item(**(fields | changes))


def paper(item_id: str) -> Item:
    return item(item_id, "paper", PAPER_DETAILS)


def figure(item_id: str, number: int, url: str | None = None, path: str | None = None) -> Figure:
    return Figure(figure_id=f"{item_id}#fig{number}", item_id=item_id, caption=f"Figure {number}.",
                  url=url, path=path, run_id="process_papers-x")  # fmt: skip


def write_arxiv(papers: list[Item], chunks: list[Chunk]) -> None:
    write_jsonl(paths.items_file("arxiv", DAY), papers)
    write_jsonl(paths.chunks_file("arxiv", DAY), chunks)
    write_jsonl(paths.figures_file("arxiv", DAY), [
        figure("arxiv:2610.13672", 1, url="https://arxiv.org/html/2610.13672v1/x1.png"),
        figure("arxiv:2610.13672", 2, path="derived/figures/arxiv/2610.13672/fig2.svg"),
    ])  # fmt: skip


def write_news(announcements: list[Item], chunks: list[Chunk]) -> None:
    """A lab's announcements: their body in chunks, and no figures (an empty file)."""
    write_jsonl(paths.items_file("labnews", DAY), announcements)
    write_jsonl(paths.chunks_file("labnews", DAY), chunks)
    write_jsonl(paths.figures_file("labnews", DAY), [])
