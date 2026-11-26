"""arXiv's HTML papers (made by LaTeXML): clean them for Docling and extract their figures.

Converting the raw pages directly (20 cs.CL papers of 2026-10-09) showed three problems:
- the page chrome (issue-report dialog, navbar, footer) ends up in the text;
- each formula appears twice: its symbols spelled out one by one, then its LaTeX;
- display equations are laid out as tables (119 of 269 "tables" were equations).
The whole day showed a fourth: each code listing comes with a download link holding the
listing again in base64 (14 papers; 5% of the tokens we embedded). clean_article() fixes all four. Docling also misses figures whose graphic is an SVG
(68 of 114), so figures() reads them from the HTML instead.
"""

import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag

# "Figure 3: …" or "Fig. 3 : …" at the start of a caption.
FIGURE_LABEL = re.compile(r"^\s*(?:Figure|Fig\.)\s*(\d+)")

# What an inline SVG figure keeps (safe_svg): drawing elements, and the HTML text LaTeXML puts in
# <foreignObject> labels. Written in SVG's own case, which the HTML parser lowercased.
SVG_TAGS = {name.lower(): name for name in (
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "text",
    "tspan", "defs", "pattern", "use", "clipPath", "symbol", "linearGradient", "radialGradient",
    "stop", "mask", "marker", "title", "desc", "foreignObject",
)}  # fmt: skip
LABEL_TAGS = {"span", "div", "p", "br", "em", "strong", "b", "i", "sub", "sup", "pre", "code",
              "cite", "small", "table", "tbody", "tr", "td"}  # fmt: skip
SVG_ATTRIBUTES = {name.lower(): name for name in (
    "viewBox", "preserveAspectRatio", "patternUnits", "patternContentUnits", "patternTransform",
    "clipPathUnits", "gradientUnits", "gradientTransform", "markerWidth", "markerHeight",
)} | {"xlink:href": "href"}  # fmt: skip


def clean_article(html: bytes) -> Tag:
    """The paper part of the page, with every formula replaced by its LaTeX source."""
    soup = BeautifulSoup(html, "lxml")
    # Everything LaTeXML generated from the paper is inside <article class="ltx_document">.
    article = soup.find("article", class_="ltx_document")
    if article is None:
        raise ValueError("no <article class='ltx_document'>: not an arXiv LaTeXML page")

    # Code listings: drop the base64 download link; the listing's own lines stay.
    for link in article.select(".ltx_listing_data"):
        link.decompose()

    # Display equations: one paragraph "$$ <latex> $$ (number)" instead of a table.
    for table in article.select("table.ltx_equation, table.ltx_equationgroup"):
        latex = " ".join(m.get("alttext", "") for m in table.find_all("math"))
        numbers = " ".join(td.get_text(strip=True) for td in table.select("td.ltx_eqn_eqno"))
        p = soup.new_tag("p")
        p.string = f"$${latex}$$ {numbers}".strip()
        table.replace_with(p)

    # Inline math: "$<latex>$", so each formula appears once.
    for math in article.find_all("math"):
        math.replace_with(f"${math.get('alttext', '')}$")
    return article


def to_html(article: Tag) -> str:
    """A minimal page around the article, for Docling's HTML backend."""
    return f"<html><body>{article}</body></html>"


@dataclass
class HtmlFigure:
    number: int  # 3 for "Figure 3"
    caption: str
    url: str | None  # the graphic on arXiv: https://arxiv.org/html/<vid>/<file>
    svg: str | None  # or the figure itself, drawn inline (TikZ): no file, no URL


def figures(article: Tag, vid: str) -> list[HtmlFigure]:
    """Numbered figures, each with its caption and its first graphic.

    `vid` is the arXiv id with version ("2610.13672v1"), so URLs point to the version we
    converted. They are on arxiv.org, where users' browsers load them; the pipeline itself
    downloads no image here.
    """
    page_url = f"https://arxiv.org/html/{vid}"
    found, seen = [], set()
    for figure in article.select("figure.ltx_figure"):
        if "ltx_figure_panel" in figure.get("class", []):
            continue  # a sub-figure (a), (b): part of its parent figure
        # The caption of this figure, not of one of its sub-figures.
        captions = [c for c in figure.find_all("figcaption") if c.find_parent("figure") is figure]
        caption = captions[-1].get_text(" ", strip=True) if captions else ""
        label = FIGURE_LABEL.match(caption)
        if not label or int(label.group(1)) in seen:
            continue  # unnumbered, or a repeat of a number we already have
        number = int(label.group(1))
        seen.add(number)

        url = svg = None
        graphic = figure.find(["img", "object"])  # the first one, for figures with panels
        if graphic is not None:
            ref = graphic.get("src") or graphic.get("data")
            absolute = urljoin(page_url, ref)  # "2610.13672v1/x1.png" -> full address
            parsed = urlparse(absolute)
            # Only this paper's own files on arXiv, never another site.
            if parsed.netloc == "arxiv.org" and parsed.path.startswith(f"/html/{vid}/"):
                url = absolute
        elif figure.find("svg") is not None:
            svg = safe_svg(figure.find("svg"))
        found.append(HtmlFigure(number, caption, url, svg))
    return found


def safe_svg(drawing: Tag) -> str:
    """An inline SVG figure as a standalone .svg file that runs and loads nothing: we may
    publish it (ADR 0046), and a browser opening it directly would run its scripts.

    Only SVG_TAGS and LABEL_TAGS stay (others are unwrapped: a link keeps its text; scripts and
    styles go entirely), with no event handlers (on*) and nothing pointing out of the file (an
    href, or a url() in a style, other than "#..."). Names get SVG's case back, so a browser
    reads viewBox and the labels.
    """
    for tag in drawing.find_all(["script", "style"]):
        tag.decompose()
    for tag in [drawing, *drawing.find_all(True)]:
        if tag.name not in SVG_TAGS and tag.name not in LABEL_TAGS:
            tag.unwrap()
            continue
        tag.name = SVG_TAGS.get(tag.name, tag.name)
        tag.attrs = {
            SVG_ATTRIBUTES.get(name, name): value
            for name, value in tag.attrs.items()
            if not name.startswith("on")
            and (name not in ("href", "xlink:href", "src") or str(value).startswith("#"))
            and not re.search(r"url\(\s*['\"]?\s*(?!#)", str(value))
        }
    for label in drawing.find_all("foreignObject"):
        for html in label.find_all(True, recursive=False):  # HTML, not SVG, inside a label
            html["xmlns"] = "http://www.w3.org/1999/xhtml"
    drawing["xmlns"] = "http://www.w3.org/2000/svg"  # needed in a standalone .svg file
    return str(drawing)
