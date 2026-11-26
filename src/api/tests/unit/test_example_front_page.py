"""Tests for the landing page's example front page (example_front_page.py): which papers it picks."""

import example_front_page
from example_front_page import first_sentence, pick


def test_each_paper_goes_to_its_best_topic_and_the_topics_take_turns(monkeypatch):
    monkeypatch.setattr(example_front_page, "SIZE", 4)
    matches = {
        "Retrieval": {"a": 0.90, "b": 0.80, "c": 0.70, "shared": 0.65},
        "Evaluation": {"d": 0.85, "shared": 0.75},
    }
    # The best paper leads; then each topic gives its best paper left, the stronger topic first.
    assert pick(matches) == [("a", "Retrieval"), ("d", "Evaluation"), ("b", "Retrieval"),
                             ("shared", "Evaluation")]  # fmt: skip


def test_a_day_with_few_matches_gives_a_shorter_page():
    assert pick({"Retrieval": {"a": 0.9}, "Evaluation": {}}) == [("a", "Retrieval")]


def test_the_summary_is_the_abstracts_first_sentence():
    abstract = "We study\n  retrieval. It works, e.g. on 3.5 datasets. More."
    assert first_sentence(abstract) == "We study retrieval."
