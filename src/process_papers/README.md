# process_papers

Second step of the Rumi pipeline. It takes the papers `ingest_papers` downloaded for one submission day, converts each one's full text with [Docling](https://github.com/docling-project/docling), lists its figures, and cuts the text into **chunks**: the passages that `index` embeds and searches. It runs offline: everything it reads is already on disk, and its models are inside the image.

## Run

```bash
docker compose run --rm --no-deps process_papers   # in Docker, with the image from the last `make run`
cd src/process_papers && uv run pytest           # tests, offline (~1 s)
# Outside Docker (downloads the tokenizer and, for PDFs, Docling's models on first use):
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 uv run python main.py
```

| Variable (in `.env`) | Meaning |
|---|---|
| `RUMI_DAY` | The submission day to process (`YYYY-MM-DD`) |

**Several tasks can share a day,** as the daily run's Cloud Run job does with 4 ([`src/daily_run`](../daily_run/)). Cloud Run tells each task its number and how many there are (`CLOUD_RUN_TASK_INDEX`, `CLOUD_RUN_TASK_COUNT`): task 1 of 4 converts papers 1, 5, 9… and writes its part of the two record files, `<day>.part-1-of-4.jsonl`. `python main.py --merge 4` then joins the 4 parts into the day's files, and writes neither if a part is missing. Without those variables, as in Compose, one task does the whole day and writes the day's files itself.

## Inputs and outputs

| | Path (under `data/`) | Content |
|---|---|---|
| Reads | `normalized/items/arxiv/<day>.jsonl` | `Item` records (which papers, HTML or PDF) |
| Reads | `raw/arxiv/<day>/` | HTML or PDF of each paper |
| Writes | `derived/chunks/arxiv/<day>.jsonl` | `Chunk` records |
| Writes | `derived/figures/arxiv/<day>.jsonl` | `Figure` records: id, caption, and the image's arXiv `url`, or a `path` when it has none |
| Writes | `derived/figures/arxiv/<id>/fig<N>.<ext>` | Only figures with no URL: drawn inside the HTML (SVG) or cropped from a PDF (PNG) |
| Writes | `manifests/process_papers/<run_id>.json` | Inputs and outputs with checksums, parameters, code version |

A chunk (abridged):

```json
{"chunk_id": "arxiv:2610.14405#c0017", "item_id": "arxiv:2610.14405", "ord": 17,
 "section_path": ["3 SPROUT", "3.2 Framework Overview"],
 "text": "This interface separates execution from search. …",
 "text_for_embedding": "SPROUT: Scaling Agentic Reinforcement Learning for … > 3 SPROUT > 3.2 Framework Overview\nThis interface …",
 "n_tokens": 287, "figure_ids": ["arxiv:2610.14405#fig3"],
 "run_id": "process_papers-20261016T192843Z", "schema_version": "1"}
```

On the whole of 2026-10-09 in cs.CL (112 papers: 105 HTML, 7 PDF), in 5 min 22 s in Docker on an Apple M4 Pro (the rerun of 2026-10-20, [`docs/pipeline-run/`](../../docs/pipeline-run/)): 9,749 chunks (median 287 tokens, 95th percentile 425, max 475; 2.67M tokens in all), 735 figures (641 with an arXiv URL; 47 inline SVGs and 47 PDF crops written as files), 1,447 links from chunks to figures. A paper takes 0.6 s as HTML (median; up to 2.4 s) and 7 to 69 s as PDF. The same day took 2.5 minutes run directly with uv on an Apple M5 (24 GB), and 15 minutes in Docker on an Apple M1 with 3.8 GB of memory, 11 of them on the 7 PDF-only papers.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: for each paper (or each of a task's share), convert → list figures → chunk; then write records and the manifest. `merge()`: join the tasks' parts |
| `arxiv_html.py` | Cleans arXiv's HTML before Docling, and reads its figures (number, caption, graphic) |
| `convert.py` | Docling conversion of HTML and PDF; heading levels and figures for PDFs |
| `chunking.py` | Docling's `HybridChunker` with the embedding model's tokenizer; text clean-up; figure links |
| `download_models.py` | Run at image build: Docling's PDF models and the tokenizer, so runs need no network |
| `tests/` | A small arXiv-style page (formulas, figures, a code listing, references), the chunk filters, and a whole run, offline |

## Design choices

- **Docling** converts both HTML and PDF into one structured document (headings, paragraphs, tables, figures with captions), runs on CPU, and is MIT-licensed. We compared it with PyMuPDF4LLM (AGPL, mixes figures with cropped equations), Marker (model weights with use restrictions) and GROBID (no figure images).
- **HTML first.** 105 of the 112 papers of 2026-10-09 had an HTML version. A paper converts in 0.6 s from HTML (median), against 7 to 69 s from a PDF, and the section levels come out right.
- **arXiv HTML is cleaned before Docling.** We keep only the paper (`<article class="ltx_document">`), dropping the site's menus and footer, and replace every formula with its LaTeX source. Without this, each formula appeared twice (symbols one by one, then LaTeX) and display equations were read as tables (119 of 269 "tables" in our first sample). We also drop the base64 copy of each code listing that arXiv adds as a download link (the listing's lines stay): on 2026-10-09 it filled 327 chunks of 10 papers, 5% of the tokens.
- **Figures come from the HTML, not from Docling.** More than half of arXiv's HTML figures are SVG (68 of 114), which Docling doesn't detect. We read each `<figure>`'s number, caption and graphic directly, and keep the graphic's **arXiv address** (pinned to the paper's version) rather than a copy: the app shows at most 3 figures per paper and loads them from there, and only those will be downloaded, later. A figure drawn inside the page (inline SVG) has no address, so we write it out as a `.svg` file. For PDFs we use the figures Docling crops, saved as PNG.
- **Inline SVG is cleaned before it is written** (`safe_svg`), since it may be published (ADR 0046) and a browser opening an SVG runs its scripts. Only drawing elements and the text of their labels stay: no scripts or styles, no `on…` handlers, no link out of the file. The names get SVG's case back (`viewBox`, `foreignObject`), which the HTML parser had lowercased: without it a browser showed these figures without any text.
- **PDF heading levels are rebuilt** from section numbers (`3.1.2` sits under `3.1`), since Docling gives every PDF heading the same level. Chunks then carry a full path such as `3. Method > 3.1. Data`.
- **Chunks follow the document structure** (Docling's `HybridChunker`): split at sections and paragraphs, merged when short, at most **512 tokens counted with the embedding model's own tokenizer** (Qwen3-Embedding-0.6B, pinned to one revision), so the count is exactly what the model sees.
- **A context prefix** is embedded with each chunk: `<paper title> > <section path>`. A passage alone ("we use 3 seeds…") often doesn't say what it is about. 48 tokens are kept free for the path, because the chunker doesn't count it for tables: without that room, 200 of 1,303 chunks went over 512.
- **Tables are written as Markdown**, not Docling's default "row, column = value" sentences, which repeated the header in every cell.
- **Junk chunks are dropped:** those with fewer than 20 letters or digits (a citation split from its sentence, "Di et al. (2019) ."; 24 on 2026-10-09), and exact repeats of another chunk of the same paper (the pieces of a long table repeat its header; 31). With the base64 listings, these fixes took the day from 10,197 to 9,749 chunks.
- **References are dropped**, appendices kept. In-page citation links (`[Xie et al.](#bib.bib22)`) keep only their text.
- **A paper that fails is skipped and logged** with its traceback (Docling can't convert it, the page isn't arXiv's, a bug on an unusual paper), so one bad file doesn't lose the day. If more than half the papers fail (of a task's share, when several share the day), it is a bug: the run stops before writing anything.
- **A PDF gets 5 minutes and 200 pages at most** (it took 7 to 69 s; the day's longest has 128 pages). A PDF that runs out of time is skipped. Docling checks its clock between pages, so it can't stop a page that hangs.

## Known limits

- Tables are a third of all chunks; one large appendix table can become dozens. How to handle them is part of our chunking comparison.
- The first chunk is the title block (authors, affiliations) in 106 of 112 papers: it has no section in 101, and the paper's title as its section in 5 (`/context-search` hides both).
- The pieces of a long table each repeat its header, so many table chunks are mostly header. Exact repeats are dropped, near-repeats are not.
- LaTeXML splits citations over lines ("(\nDevlin et al., 2019\n)"), which stays in about a fifth of the chunks.
- A figure with several panels keeps only its first panel's image.
- PDFs: the paper title is sometimes read as a section heading (it then appears twice in the prefix), the reading order can be off (a section before the abstract), and papers that don't number their sections keep flat headings.
- The manifest checksums the chunk and figure record files, not the few image files we write; the `Figure` records list their paths.
- The image is about 1.1 GB compressed, mostly PyTorch (CPU build) and Docling's PDF models.
