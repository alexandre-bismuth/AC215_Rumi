"""process_papers: one day of downloaded papers -> Chunks and Figures.

Reads:  normalized/items/arxiv/<day>.jsonl and raw/arxiv/<day>/ (HTML or PDF)
Writes: derived/chunks/arxiv/<day>.jsonl, derived/figures/arxiv/<day>.jsonl,
        derived/figures/arxiv/<id>/fig<N>.<ext> (figures with no URL), plus a run manifest

For each paper:
1. convert its full text with Docling (HTML is cleaned first, see arxiv_html.py)
2. list its numbered figures: from the HTML (Docling misses SVG figures), each with its
   arXiv URL, or from the PDF, cropped by Docling
3. cut it into chunks (chunking.py), each listing the figures it mentions

No network: ingest_papers downloaded the papers, figures stay on arXiv (only the few
shown to users are fetched, later), and the tokenizer and Docling's PDF models come
with the image.

Several tasks can share a day, each on its own machine (the daily run's Cloud Run job,
src/daily_run): a task converts its share of the papers and writes its part of the two
record files; `main.py --merge <tasks>` then joins the parts into the day's files.
"""

import argparse
import logging
import os
import time
from datetime import date
from importlib.metadata import version

import arxiv_html
import chunking
import convert
from rumi_common import paths
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.manifest import Run
from rumi_common.schemas import Chunk, Figure, Item

log = logging.getLogger("process_papers")


def html_figures(item: Item, article, run_id: str) -> list[Figure]:
    """One Figure per numbered HTML figure: its arXiv URL, or, for a figure drawn inside
    the page (inline SVG), the .svg file written from the saved HTML."""
    local_id = item.item_id.split(":", 1)[1]
    vid = f"{local_id}v{item.details.version}"
    records = []
    for fig in arxiv_html.figures(article, vid):
        if fig.url:
            records.append(figure_record(item, fig.number, fig.caption, run_id, url=fig.url))
        elif fig.svg:
            target = paths.figures_dir(item.item_id) / f"fig{fig.number}.svg"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(fig.svg, encoding="utf-8")
            records.append(figure_record(item, fig.number, fig.caption, run_id, path=target))
        # else: a numbered figure with no graphic, nothing to show
    return records


def pdf_figures(item: Item, doc, run_id: str) -> list[Figure]:
    """Save each numbered figure Docling cropped from the PDF as fig<N>.png."""
    out_dir = paths.figures_dir(item.item_id)
    records = []
    for fig in convert.pdf_figures(doc):
        target = out_dir / f"fig{fig.number}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        fig.image.save(target)
        records.append(figure_record(item, fig.number, fig.caption, run_id, path=target))
    return records


def figure_record(
    item: Item, number: int, caption: str, run_id: str, url: str | None = None, path=None
) -> Figure:
    """A Figure with its arXiv `url`, or the `path` of our file when it has no URL."""
    return Figure(
        figure_id=f"{item.item_id}#fig{number}",
        item_id=item.item_id,
        caption=caption or None,
        url=url,
        path=paths.relative(path) if path else None,
        run_id=run_id,
    )


def this_task() -> tuple[int, int]:
    """Which task this is, from 0, and how many share the day: Cloud Run tells each task of a
    job. Anywhere else (Compose, a laptop) one task does the whole day."""
    index = int(os.environ.get("CLOUD_RUN_TASK_INDEX", "0"))
    return index, int(os.environ.get("CLOUD_RUN_TASK_COUNT", "1"))


def run_day(day: date, task: int = 0, tasks: int = 1) -> None:
    """Convert the day's papers, or with several tasks this task's share of them."""
    params = {
        "day": day.isoformat(),
        "tokenizer": f"{chunking.EMBEDDING_MODEL}@{chunking.EMBEDDING_REVISION}",
        "max_tokens": chunking.MAX_TOKENS,
        "path_allowance": chunking.PATH_ALLOWANCE,
        "drop_sections": list(chunking.DROP_SECTIONS),
        "docling": version("docling"),
    }
    if tasks > 1:
        params["part"] = f"{task + 1} of {tasks}"
    run = Run("process_papers", params=params)
    items_file = paths.items_file("arxiv", day)
    raw = paths.raw_dir("arxiv", day)
    # Every `tasks`-th paper: the slow ones (PDFs) are spread over the day, so the shares take
    # about as long (12/08's papers in 4 shares: about 31 to 38 minutes, from each paper's time).
    items = read_jsonl(items_file, Item)[task::tasks]
    run.add_input(items_file)
    run.add_input(raw)

    converter = convert.make_converter()
    tokenizer = chunking.load_tokenizer()
    chunks, figures, failed = [], [], []
    for i, item in enumerate(items, 1):
        local_id = item.item_id.split(":", 1)[1]
        fmt = item.details.fulltext_format if item.details else None
        start = time.monotonic()
        try:
            if fmt == "html":
                article = arxiv_html.clean_article((raw / "html" / f"{local_id}.html").read_bytes())
                doc = convert.convert_html(converter, article, f"{local_id}.html")
                paper_figures = html_figures(item, article, run.run_id)
            elif fmt == "pdf":
                doc = convert.convert_pdf(converter, raw / "pdf" / f"{local_id}.pdf")
                paper_figures = pdf_figures(item, doc, run.run_id)
            else:
                log.info("[%d/%d] %s: no full text, skipped", i, len(items), local_id)
                continue
            numbers = {int(f.figure_id.rsplit("#fig", 1)[1]) for f in paper_figures}
            paper_chunks = chunking.chunk_document(doc, item, tokenizer, numbers, run.run_id)
        # A paper that fails (Docling can't convert it, the page isn't arXiv's, an unusual
        # paper hits a bug) is skipped and logged with its traceback; the day goes on.
        except Exception:
            log.exception("[%d/%d] %s: failed", i, len(items), local_id)
            failed.append(local_id)
            continue
        chunks += paper_chunks
        figures += paper_figures
        log.info(
            "[%d/%d] %s %s: %d chunks, %d figures, %.1f s",
            i, len(items), local_id, fmt, len(paper_chunks), len(paper_figures),
            time.monotonic() - start,
        )  # fmt: skip

    # Most papers failing is a bug, not bad papers: stop before index loads a near-empty day.
    if len(failed) > len(items) / 2:
        raise SystemExit(f"{len(failed)} of {len(items)} papers failed: see the errors above")
    chunks_file, figures_file = paths.chunks_file("arxiv", day), paths.figures_file("arxiv", day)
    if tasks > 1:  # this task's parts; merge() makes the day's files from every task's
        chunks_file = paths.part_file(chunks_file, task, tasks)
        figures_file = paths.part_file(figures_file, task, tasks)
    write_jsonl(chunks_file, chunks)
    write_jsonl(figures_file, figures)
    run.add_output(chunks_file)
    run.add_output(figures_file)
    log.info("Chunks: %d. Figures: %d. Failed: %s", len(chunks), len(figures), failed or "none")
    log.info("wrote %s", run.save())


def merge(day: date, tasks: int) -> None:
    """Join the parts `tasks` tasks wrote into the day's chunks and figures files, the ones
    `index` reads. A part that is missing stops it before it writes anything: a task did not
    finish."""
    run = Run("process_papers", params={"day": day.isoformat(), "merge": tasks})
    joined = {}
    for file, model in [(paths.chunks_file("arxiv", day), Chunk),
                        (paths.figures_file("arxiv", day), Figure)]:  # fmt: skip
        joined[file] = []
        for task in range(tasks):
            part = paths.part_file(file, task, tasks)
            joined[file] += read_jsonl(part, model)
            run.add_input(part)
    for file, records in joined.items():  # only once every part of both files was read
        write_jsonl(file, records)
        run.add_output(file)
        log.info("%s: %d records from %d parts", paths.relative(file), len(records), tasks)
    log.info("wrote %s", run.save())


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("docling").setLevel(logging.WARNING)  # several lines per paper otherwise
    p = argparse.ArgumentParser(description="Convert one day of papers into chunks and figures.")
    p.add_argument("--merge", type=int, metavar="TASKS", help="join the parts TASKS tasks wrote")
    args = p.parse_args()
    day = date.fromisoformat(os.environ["RUMI_DAY"])  # the day to process, from .env
    if args.merge:
        merge(day, args.merge)
    else:
        run_day(day, *this_task())
