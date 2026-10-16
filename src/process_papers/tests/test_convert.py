"""convert.py: Docling's HTML backend needs no model and no network; PDF is not tested here."""

from pathlib import Path

from arxiv_html import clean_article
from convert import convert_html, make_converter, rebuild_heading_levels
from docling_core.types.doc import DocItemLabel, DoclingDocument

PAGE = (Path(__file__).parent / "fixtures" / "page.html").read_bytes()


def test_rebuild_heading_levels_from_section_numbers():
    doc = DoclingDocument(name="pdf")
    for text in ["3. Method", "3.1. Data", "3.1.2. Audio", "Abstract", "4 Results"]:
        doc.add_heading(text, level=1)  # how Docling reads every PDF heading
    rebuild_heading_levels(doc)
    assert [h.level for h in doc.texts] == [1, 2, 3, 1, 1]


def test_convert_html_keeps_headings_and_no_equation_tables():
    doc = convert_html(make_converter(), clean_article(PAGE), "page.html")
    labels = [item.label for item, _ in doc.iterate_items()]
    assert DocItemLabel.TITLE in labels
    headings = [t.text for t in doc.texts if t.label == DocItemLabel.SECTION_HEADER]
    assert "1 Introduction" in headings
    assert doc.tables == []  # the equation became a paragraph
