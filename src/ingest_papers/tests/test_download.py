"""download.py parts that need no network."""

from pathlib import Path

from download import figure_files, is_arxiv_html

FIXTURES = Path(__file__).parent / "fixtures"


def test_figure_files_finds_img_and_svg_object_once():
    files = figure_files((FIXTURES / "page.html").read_bytes(), "2610.00001v1")
    assert files == [
        (
            "https://arxiv.org/html/2610.00001v1/x1.png",
            "x1.png",
        ),  # also used by the panel: kept once
        ("https://arxiv.org/html/2610.00001v1/plots/x2.svg", "plots/x2.svg"),
    ]


def test_figure_files_ignores_page_chrome_and_outside_files():
    urls = [url for url, _ in figure_files((FIXTURES / "page.html").read_bytes(), "2610.00001v1")]
    assert not any("static.arxiv.org" in u for u in urls)  # header logo is outside <article>
    assert not any("example.com" in u or "secret" in u for u in urls)


def test_is_arxiv_html():
    assert is_arxiv_html((FIXTURES / "page.html").read_bytes())
    assert not is_arxiv_html(b"<html><body>Conversion failed</body></html>")
