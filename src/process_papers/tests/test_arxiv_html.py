"""arxiv_html.py on a small saved page: no network, no Docling."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from arxiv_html import clean_article, figures

PAGE = (Path(__file__).parent / "fixtures" / "page.html").read_bytes()


def test_clean_article_drops_page_chrome():
    text = clean_article(PAGE).get_text()
    assert "Report GitHub Issue" not in text  # header
    assert "Instructions for reporting errors" not in text  # footer
    assert "A Test Paper" in text


def test_clean_article_turns_math_into_latex_once():
    article = clean_article(PAGE)
    text = article.get_text()
    assert article.find("math") is None
    assert "$p_{\\theta}$" in text and "θ" not in text  # inline: LaTeX only
    assert article.select("table.ltx_equation") == []  # no longer a "table"
    assert "$$E=mc^{2}$$ (1)" in text  # display equation with its number


def test_clean_article_keeps_code_listings_without_their_base64_copy():
    html = str(clean_article(PAGE))
    assert "print(1)" in html and "base64" not in html


def test_clean_article_rejects_other_pages():
    with pytest.raises(ValueError, match="ltx_document"):
        clean_article(b"<html><body><p>Conversion failed</p></body></html>")


def test_figures_numbered_with_their_first_graphic():
    found = {f.number: f for f in figures(clean_article(PAGE), "2610.00001v1")}
    assert sorted(found) == [1, 2, 3]  # the unnumbered figure is skipped
    assert found[1].url == "https://arxiv.org/html/2610.00001v1/x1.png"
    # Fig. 2 is an SVG <object> with two panels: the first panel's graphic is kept.
    assert found[2].url == "https://arxiv.org/html/2610.00001v1/plots/x2.svg"
    assert found[3].url is None and 'xmlns="http://www.w3.org/2000/svg"' in found[3].svg


def test_figure_captions_are_the_figures_own():
    found = {f.number: f for f in figures(clean_article(PAGE), "2610.00001v1")}
    assert found[1].caption == "Figure 1: A raster figure with $\\alpha$ ."
    assert found[2].caption.startswith("Fig. 2")  # not the panel's "(a) Left panel"


def test_inline_svg_keeps_drawing_and_labels_but_nothing_that_runs_or_loads():
    page = b"""<html><body><article class="ltx_document">
    <figure class="ltx_figure"><svg viewBox="0 0 10 10" onload="alert(1)">
      <script>alert(2)</script><style>svg{background:url(https://evil.test/x)}</style>
      <defs><clipPath id="c"><path d="M0 0"/></clipPath></defs>
      <path d="M1 1" style="fill:url(https://evil.test/x.png)"/><path d="M2 2" fill="url(#c)"/>
      <use href="#c"/><use href="https://evil.test/sprite.svg#x"/>
      <image href="https://evil.test/track.png"/>
      <set attributeName="href" to="javascript:alert(3)"/>
      <a href="javascript:alert(4)"><text>linked label</text></a>
      <foreignObject width="9" height="9"><span onclick="alert(5)">a label</span>
        <iframe src="javascript:alert(6)"></iframe></foreignObject>
    </svg><figcaption>Figure 1: A drawing.</figcaption></figure>
    </article></body></html>"""
    [figure] = figures(clean_article(page), "2610.00001v1")
    svg = figure.svg
    for gone in ("alert", "evil.test", "<script", "<style", "<image", "<set", "<a ", "<iframe"):
        assert gone not in svg
    assert "linked label" in svg and "a label" in svg  # the text stays
    assert '<use href="#c"' in svg and 'fill="url(#c)"' in svg  # links inside the file stay
    # SVG's case is back (an .svg file is XML: viewbox and foreignobject would mean nothing).
    assert 'viewBox="0 0 10 10"' in svg and "<clipPath" in svg and "<foreignObject" in svg
    assert '<span xmlns="http://www.w3.org/1999/xhtml">' in svg  # a label is HTML
    ET.fromstring(svg)  # a well-formed file
