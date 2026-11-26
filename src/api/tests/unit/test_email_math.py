"""Tests for the weekly email's math, written as plain text (app_routes.plain_math)."""

from app_routes import plain_math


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
