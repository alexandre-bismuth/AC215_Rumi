"""arxiv_html.py on a small saved page: no network, no Docling."""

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
