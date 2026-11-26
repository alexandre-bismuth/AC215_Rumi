"""chunking.py, with an in-memory tokenizer (conftest.py) so nothing is downloaded."""

import time
from datetime import UTC, datetime
from pathlib import Path

from arxiv_html import clean_article
from chunking import MAX_TOKENS, chunk_document, clean_text, mentioned_figures
from convert import convert_html, make_converter
from docling_core.types.doc import DocItemLabel, DoclingDocument
from rumi_common.schemas import Item

PAGE = (Path(__file__).parent / "fixtures" / "page.html").read_bytes()
ITEM = Item(
    item_id="arxiv:2610.00001",
    kind="paper",
    source="arxiv",
    title="A Test Paper",
    text="An abstract.",
    url="https://arxiv.org/abs/2610.00001",
    published_at=datetime(2026, 10, 9, tzinfo=UTC),
    ingested_at=datetime(2026, 10, 9, tzinfo=UTC),
    run_id="ingest_papers-test",
)


def test_clean_text_unwraps_in_page_links():
    assert clean_text("see [Xie et al. [2026]](#bib.bib22) .") == "see Xie et al. [2026] ."
    assert clean_text("as in [\n22\n] and [link](https://x.org)") == (
        "as in [22] and [link](https://x.org)"  # links to other pages stay
    )


def test_mentioned_figures_keeps_only_existing_ones():
    text = "Figure 1 and Fig. 2 show it; Figure 9 is in another paper."
    assert mentioned_figures(text, {1, 2, 3}) == [1, 2]


def test_chunk_document(word_tokenizer):
    doc = convert_html(make_converter(), clean_article(PAGE), "page.html")
    chunks = chunk_document(doc, ITEM, word_tokenizer, {1, 2, 3}, "process_papers-test")
    assert chunks, "expected at least one chunk"
    assert [c.ord for c in chunks] == list(range(len(chunks)))
    assert all(c.chunk_id == f"arxiv:2610.00001#c{c.ord:04d}" for c in chunks)
    assert all(c.text_for_embedding.startswith("A Test Paper") for c in chunks)
    assert all(c.n_tokens <= MAX_TOKENS for c in chunks)
    assert not any("References" in c.section_path for c in chunks)  # dropped
    assert not any("](#" in c.text for c in chunks)  # in-page links cleaned
    # Section 1 is short, so its text and the three captions form one chunk, which links
    # every figure it mentions or captions (not the unnumbered one).
    intro = next(c for c in chunks if c.section_path == ["1 Introduction"])
    assert intro.figure_ids == [f"arxiv:2610.00001#fig{n}" for n in (1, 2, 3)]


def test_chunk_document_drops_repeats_and_near_empty_chunks(word_tokenizer):
    doc = DoclingDocument(name="t")
    for heading, text in [
        ("2 Results", "Table header | accuracy | recall | precision | of every model we ran"),
        ("3 More results", "Table header | accuracy | recall | precision | of every model we ran"),
        ("4 Notes", "Di et al. (2019) ."),  # a split-off citation tail
    ]:
        doc.add_heading(heading)
        doc.add_text(label=DocItemLabel.PARAGRAPH, text=text)
    chunks = chunk_document(doc, ITEM, word_tokenizer, set(), "process_papers-test")
    assert [(c.ord, c.section_path) for c in chunks] == [(0, ["2 Results"])]


def test_clean_text_takes_linear_time_on_long_spaces():
    # The old pattern took 1.7 s on 2,000 spaces after a "[", 8 times longer per doubling.
    start = time.perf_counter()
    assert clean_text("[" + " " * 20_000 + "x") == "[ x"
    assert time.perf_counter() - start < 1


def test_a_very_long_title_still_leaves_room_for_text(word_tokenizer):
    doc = DoclingDocument(name="t")
    doc.add_heading("1 Intro")
    doc.add_text(label=DocItemLabel.PARAGRAPH, text="Some words about the method we propose here.")
    long_title = ITEM.model_copy(update={"title": " ".join(["word"] * 600)})  # > MAX_TOKENS
    chunks = chunk_document(doc, long_title, word_tokenizer, set(), "process_papers-test")
    assert [c.text for c in chunks] == ["Some words about the method we propose here."]
