"""ingest_papers: arXiv papers of one submission day -> raw files + normalized Items.

    uv run python main.py --date 2026-10-09 --categories cs.CL cs.LG

Steps:
1. listing: query the arXiv API per category, save each response page (raw)
2. full text: HTML, or the PDF if there is no HTML (HTML converts ~15x faster)
3. figure files referenced by the HTML (so process_papers runs offline)
4. normalize: one Item per paper -> /data/normalized/items/arxiv/<date>.jsonl
5. manifest: what this run read and wrote

<date> is the UTC submission date we query, so re-running the same day reuses
the same folder and skips what is already downloaded.
"""

import argparse
import json
import logging
from collections import Counter

from arxiv_client import ArxivClient
from download import download_figures, download_fulltext, download_listing
from manifest import new_run_id, sha256, utc_now, write_manifest
from normalize import SCHEMA_VERSION, license_of, to_item
from paths import DATA_DIR, items_path, raw_dir

STEP = "ingest_papers"
log = logging.getLogger(STEP)


def rel(path) -> str:
    """Path relative to the data folder, so manifests read the same on any machine."""
    return str(path.relative_to(DATA_DIR))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--date", required=True, help="UTC submission date, YYYY-MM-DD")
    p.add_argument("--categories", nargs="+", default=["cs.CL"], help="arXiv categories (default: cs.CL)")
    p.add_argument("--max-papers", type=int, help="keep only the N newest papers (for quick tests)")
    p.add_argument("--skip-figures", action="store_true", help="don't download figure files")
    p.add_argument("--refresh-listing", action="store_true", help="re-query the API even if pages are saved")
    return p.parse_args()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # one line per request is too much
    args = parse_args()
    started_at, run_id = utc_now(), new_run_id(STEP)
    raw = raw_dir("arxiv", args.date)
    client = ArxivClient()

    # 1. Listing. A paper can appear in several categories (cross-lists): keep it once.
    papers: dict[str, dict] = {}
    for category in args.categories:
        for paper in download_listing(client, category, args.date, raw / "listing", args.refresh_listing):
            papers.setdefault(paper["id"], paper)
    selected = list(papers.values())[: args.max_papers]  # API order: newest first
    log.info("%d unique papers, processing %d", len(papers), len(selected))

    # 2-4. Full text, figures, Item. One failing paper must not stop the batch.
    ingested_at = utc_now()
    items, formats, n_figure_files, failed = [], Counter(), 0, []
    for i, paper in enumerate(selected, 1):
        try:
            fulltext_format = download_fulltext(client, paper, raw)
            license_ = None
            if fulltext_format == "html":
                html = (raw / "html" / f"{paper['id']}.html").read_bytes()
                license_ = license_of(html)
                if not args.skip_figures:
                    n_figure_files += download_figures(client, paper, raw)
        except Exception as err:
            log.error("%s: failed (%s)", paper["id"], err)
            failed.append(paper["id"])
            fulltext_format, license_ = "none", None
        formats[fulltext_format] += 1
        items.append(to_item(paper, fulltext_format, license_, run_id, ingested_at))
        log.info("[%d/%d] %s %s", i, len(selected), paper["id"], fulltext_format)
    client.close()

    out = items_path("arxiv", args.date)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as f:
        for item in items:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")

    # 5. Manifest. The input is the arXiv API itself, so the saved listing pages
    #    (with checksums) are what pins down the data version.
    pages = sorted(p for c in args.categories for p in (raw / "listing").glob(f"{c}_*.xml"))
    manifest = write_manifest(
        STEP, run_id, started_at, SCHEMA_VERSION,
        params=vars(args),
        inputs=[{"path": rel(p), "sha256": sha256(p)} for p in pages],
        outputs=[
            {"path": rel(out), "sha256": sha256(out), "records": len(items)},
            {"path": rel(raw), "fulltext": dict(formats), "figure_files": n_figure_files, "failed": failed},
        ],
    )
    log.info("Items: %s (%d). Full text: %s. Figure files: %d. Failed: %d. Manifest: %s",
             out, len(items), dict(formats), n_figure_files, len(failed), manifest)


if __name__ == "__main__":
    main()
