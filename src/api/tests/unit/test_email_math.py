"""Tests for the weekly email: its math, written as plain text (app_routes.plain_math), and its
links to items (app_routes.item_path)."""

from app_routes import item_path, plain_math


def test_math_becomes_plain_characters():
    assert plain_math(r"$\alpha$-divergence over $\mathbb{R}^n$") == "α-divergence over ℝ^n"


def test_latex_escapes_and_ranges_outside_math_are_undone():
    assert plain_math(r"gains of 72--76\% on F1") == "gains of 72–76% on F1"


def test_a_bare_percent_in_math_does_not_hide_the_rest():
    assert plain_math("from $32$--$52%$ of the time") == "from 32–52% of the time"


def test_escaped_dollars_are_not_math():
    assert plain_math(r"costs \$5 to \$10") == "costs $5 to $10"


def test_text_without_math_is_kept():
    text = "Retrieval -- and reranking: a table |---| stays"
    assert plain_math(text) == text


def test_an_items_link_keeps_its_colon_and_encodes_the_rest():
    assert item_path("arxiv:2506.05176") == "/items/arxiv:2506.05176"
    assert item_path("odd:a/b?c") == "/items/odd:a%2Fb%3Fc"  # as itemHref in lib/ids.js
