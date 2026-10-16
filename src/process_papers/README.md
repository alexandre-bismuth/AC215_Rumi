# process_papers

Second step of the Rumi pipeline. It takes the papers `ingest_papers` downloaded for one submission day, converts each one's full text with [Docling](https://github.com/docling-project/docling), saves its figures, and cuts the text into **chunks**: the passages that `index` embeds and searches. It runs offline: everything it reads is already on disk, and its models are inside the image.

## Run

```bash
docker compose run --rm --build process_papers   # in Docker (or `make run` for the whole pipeline)
cd src/process_papers && uv run pytest           # tests, offline (~1 s)
# Outside Docker (downloads the tokenizer and, for PDFs, Docling's models on first use):
RUMI_DATA_DIR=../../data RUMI_DAY=2026-10-09 uv run python main.py
```

| Variable (in `.env`) | Meaning |
|---|---|
| `RUMI_DAY` | The submission day to process (`YYYY-MM-DD`) |

## Inputs and outputs

| | Path (under `data/`) | Content |
|---|---|---|
| Reads | `normalized/items/arxiv/<day>.jsonl` | `Item` records (which papers, HTML or PDF) |
| Reads | `raw/arxiv/<day>/` | HTML or PDF of each paper, and the HTML's figure files |
| Writes | `derived/chunks/<day>.jsonl` | `Chunk` records |
| Writes | `derived/figures/<day>.jsonl` | `Figure` records: id, caption, image path |
| Writes | `derived/figures/arxiv/<id>/fig<N>.<ext>` | Figure images (SVG or PNG) |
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

On the 20 newest cs.CL papers of 2026-10-09: 1,963 chunks (median 302 tokens, 95th percentile 447, max 464), 154 figures (94 SVG, 60 PNG), 319 links from chunks to figures, 0.1 to 1.5 s per paper.

## Code

| File | What it does |
|---|---|
| `main.py` | `run_day()`: for each paper, convert → save figures → chunk; then write records and the manifest |
| `arxiv_html.py` | Cleans arXiv's HTML before Docling, and reads its figures (number, caption, graphic) |
| `convert.py` | Docling conversion of HTML and PDF; heading levels and figures for PDFs |
| `chunking.py` | Docling's `HybridChunker` with the embedding model's tokenizer; text clean-up; figure links |
| `download_models.py` | Run at image build: Docling's PDF models and the tokenizer, so runs need no network |
| `tests/` | A small arXiv-style page with every case we handle, and a whole run on it, offline |

## Design choices

- **Docling** converts both HTML and PDF into one structured document (headings, paragraphs, tables, figures with captions), runs on CPU, and is MIT-licensed. We compared it with PyMuPDF4LLM (AGPL, mixes figures with cropped equations), Marker (model weights with use restrictions) and GROBID (no figure images).
- **HTML first.** 18 of our first 20 papers had an HTML version. Docling reads it in about 0.1 s, against 6 to 30 s for a PDF, and the section levels come out right.
- **arXiv HTML is cleaned before Docling.** We keep only the paper (`<article class="ltx_document">`), dropping the site's menus and footer, and replace every formula with its LaTeX source. Without this, each formula appeared twice (symbols one by one, then LaTeX) and display equations were read as tables (119 of 269 "tables" in our first sample).
- **Figures come from the HTML, not from Docling.** More than half of arXiv's HTML figures are SVG (68 of 114), which Docling doesn't detect. We read each `<figure>`'s number, caption and graphic directly. For PDFs we use the figures Docling crops.
- **PDF heading levels are rebuilt** from section numbers (`3.1.2` sits under `3.1`), since Docling gives every PDF heading the same level. Chunks then carry a full path such as `3. Method > 3.1. Data`.
- **Chunks follow the document structure** (Docling's `HybridChunker`): split at sections and paragraphs, merged when short, at most **512 tokens counted with the embedding model's own tokenizer** (Qwen3-Embedding-0.6B, pinned to one revision), so the count is exactly what the model sees.
- **A context prefix** is embedded with each chunk: `<paper title> > <section path>`. A passage alone ("we use 3 seeds…") often doesn't say what it is about. 48 tokens are kept free for the path, because the chunker doesn't count it for tables: without that room, 200 of 1,303 chunks went over 512.
- **Tables are written as Markdown**, not Docling's default "row, column = value" sentences, which repeated the header in every cell.
- **References are dropped**, appendices kept. In-page citation links (`[Xie et al.](#bib.bib22)`) keep only their text.
- **Expected failures skip one paper** (Docling can't convert it, the page isn't an arXiv HTML page, a file is missing); any other error is a bug and stops the run, so no manifest is written for it.

## Known limits

- Tables are a third of all chunks; one large appendix table can become dozens. How to handle them is part of our chunking comparison.
- Each paper's first chunk has no section (20 of 20 in our sample); the ones we read are the author list and affiliations.
- A figure with several panels keeps only its first panel's image.
- PDFs: the paper title is sometimes read as a section heading (it then appears twice in the prefix), the reading order can be off (a section before the abstract), and papers that don't number their sections keep flat headings.
- The manifest checksums the chunk and figure files, not each figure image; the `Figure` records list the image paths.
- The image is about 1.1 GB compressed, mostly PyTorch (CPU build) and Docling's PDF models.
