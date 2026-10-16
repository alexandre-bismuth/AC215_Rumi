"""ingest_papers: arXiv papers of one submission day -> raw files + normalized Items.

Reads:  the arXiv API and arxiv.org (the only step that uses the network)
Writes: raw/arxiv/<day>/ (listing pages, HTML or PDF, figure files),
        normalized/items/arxiv/<day>.jsonl, plus a run manifest

Steps:
1. listing: query the arXiv API per category, save each response page (raw)
2. full text: HTML, or the PDF if there is no HTML (HTML converts ~15x faster)
3. figure files referenced by the HTML (so process_papers runs offline)
4. normalize: one Item per paper
5. manifest: what this run wrote

<day> is the UTC submission date (RUMI_DAY in .env), so re-running the same day
reuses the same folder and skips what is already downloaded.
"""

import argparse
import logging
import os
from collections import Counter
from datetime import UTC, date, datetime

import httpx
from arxiv_client import ArxivClient
from download import download_figures, download_fulltext, download_listing
from normalize import license_of, to_item
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.manifest import Run

log = logging.getLogger("ingest_papers")


def run_day(
    day: date,
    categories: list[str],
    max_papers: int | None = None,
    skip_figures: bool = False,
    refresh_listing: bool = False,
) -> None:
    run = Run(
        "ingest_papers",
        params={
            "day": day.isoformat(),
            "categories": categories,
            "max_papers": max_papers,
            "skip_figures": skip_figures,
        },
    )
    raw = paths.raw_dir("arxiv", day)
    client = ArxivClient()

    # 1. Listing. A paper can appear in several categories (cross-lists): keep it once.
    papers: dict[str, dict] = {}
    for category in categories:
        for paper in download_listing(client, category, day, raw / "listing", refresh_listing):
            papers.setdefault(paper["id"], paper)
    selected = list(papers.values())[:max_papers]  # API order: newest first
    log.info("%d unique papers, processing %d", len(papers), len(selected))

    # 2-4. Full text, figures, Item. One failing paper must not stop the batch.
    ingested_at = datetime.now(UTC)
    items, formats, n_figure_files, failed = [], Counter(), 0, []
    for i, paper in enumerate(selected, 1):
        try:
            fulltext_format = download_fulltext(client, paper, raw)
            license_ = None
            if fulltext_format == "html":
                html = (raw / "html" / f"{paper['id']}.html").read_bytes()
                license_ = license_of(html)
                if not skip_figures:
                    n_figure_files += download_figures(client, paper, raw)
        # Expected failures only: network (httpx), giving up after retries (RuntimeError),
        # disk (OSError), unparsable HTML (ValueError). A bug in our code still stops the run.
        except (httpx.HTTPError, RuntimeError, OSError, ValueError) as err:
            log.error("%s: failed (%s)", paper["id"], err)
            failed.append(paper["id"])
            fulltext_format, license_ = None, None
        formats[fulltext_format or "none"] += 1
        items.append(to_item(paper, fulltext_format, license_, run.run_id, ingested_at))
        log.info("[%d/%d] %s %s", i, len(selected), paper["id"], fulltext_format)
    client.close()

    out = paths.items_file("arxiv", day)
    write_jsonl(out, items)

    # 5. Manifest. The data comes from the arXiv API, so there is no input file: the raw
    #    folder (one checksum over listing pages, HTML, PDFs and figures) pins it down.
    run.add_output(raw)
    run.add_output(out)
    log.info(
        "Items: %d. Full text: %s. Figure files: %d. Failed: %s",
        len(items), dict(formats), n_figure_files, failed or "none",
    )  # fmt: skip
    log.info("wrote %s", run.save())


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fetch one day of arXiv papers (day from RUMI_DAY).")
    p.add_argument("--categories", nargs="+", default=["cs.CL"], help="default: cs.CL")
    p.add_argument("--max-papers", type=int, help="keep only the N newest papers (quick tests)")
    p.add_argument("--skip-figures", action="store_true", help="don't download figure files")
    p.add_argument(
        "--refresh-listing", action="store_true", help="re-query the API even if pages are saved"
    )
    return p.parse_args()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too much
    args = parse_args()
    run_day(
        date.fromisoformat(os.environ["RUMI_DAY"]),  # the day to process, from .env
        args.categories,
        args.max_papers,
        args.skip_figures,
        args.refresh_listing,
    )
