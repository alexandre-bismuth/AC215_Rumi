"""Docling: HTML or PDF -> DoclingDocument (structured text: headings, paragraphs, tables).

HTML goes through Docling's HTML backend (no models, ~0.1 s per paper). PDF goes through
its layout and table models on CPU (~8 s per paper once the models are cached).
"""

import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from arxiv_html import FIGURE_LABEL, to_html
from bs4 import Tag
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, DocumentStream, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DoclingDocument, SectionHeaderItem
from PIL.Image import Image

# A numbered heading: "3.1.2. Text Modification" or "4 Results".
HEADING_NUMBER = re.compile(r"^(\d+(?:\.\d+)*)\.?\s")
# Limits for one PDF, so a huge or broken file can't hold up the day (arXiv PDFs took 6-30 s
# each, ADR 0019). Docling checks the time between pages; a paper it stops is skipped.
PDF_TIMEOUT_S = 300
PDF_MAX_PAGES = 200  # pages after it are left out; 2026-10-09's longest PDF has 128


def make_converter() -> DocumentConverter:
    """One converter for both formats.

    PDF: CPU only, and no OCR, since arXiv PDFs are born digital (the text is already
    in the file); keep figure images so we can save them.
    """
    pdf_options = PdfPipelineOptions(
        do_ocr=False,
        generate_picture_images=True,
        accelerator_options=AcceleratorOptions(device="cpu", num_threads=4),
        document_timeout=PDF_TIMEOUT_S,
    )
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_options)}
    )


def convert_html(converter: DocumentConverter, article: Tag, name: str) -> DoclingDocument:
    """Convert a cleaned arXiv article (arxiv_html.clean_article). It stays in memory."""
    stream = BytesIO(to_html(article).encode("utf-8"))
    return converter.convert(DocumentStream(name=name, stream=stream)).document


def convert_pdf(converter: DocumentConverter, path: Path) -> DoclingDocument:
    result = converter.convert(path, page_range=(1, PDF_MAX_PAGES))
    if result.status != ConversionStatus.SUCCESS:  # e.g. stopped by the timeout: part of a paper
        raise ValueError(f"Docling: {result.status.value}")
    doc = result.document
    rebuild_heading_levels(doc)
    return doc


def rebuild_heading_levels(doc: DoclingDocument) -> None:
    """Docling gives every PDF heading level 1. Use the section numbers instead.

    "3.1.2. Text Modification" -> level 3, so chunks get a path like
    ["3. Method", "3.1. Augmentation", "3.1.2. Text Modification"]. Unnumbered
    headings stay at level 1 (some papers number nothing, e.g. APA style).
    """
    for item in doc.texts:
        if isinstance(item, SectionHeaderItem):
            number = HEADING_NUMBER.match(item.text)
            item.level = number.group(1).count(".") + 1 if number else 1


@dataclass
class PdfFigure:
    number: int
    caption: str
    image: Image


def pdf_figures(doc: DoclingDocument) -> list[PdfFigure]:
    """Numbered figures Docling found in a PDF, with their cropped images."""
    found, seen = [], set()
    for picture in doc.pictures:
        caption = picture.caption_text(doc)
        label = FIGURE_LABEL.match(caption)
        image = picture.get_image(doc)
        if label and image is not None and int(label.group(1)) not in seen:
            seen.add(int(label.group(1)))
            found.append(PdfFigure(int(label.group(1)), caption, image))
    return found
