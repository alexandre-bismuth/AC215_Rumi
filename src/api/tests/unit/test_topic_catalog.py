"""The topic catalog file (topic_catalog.json) holds together: the home tags papers with it."""

from collections import Counter

import topics

IDS = {t["id"] for t in topics.CATALOG}


def test_ids_are_unique_and_kinds_known():
    counts = Counter(t["id"] for t in topics.CATALOG)
    assert [i for i, n in counts.items() if n > 1] == []
    assert {t["kind"] for t in topics.CATALOG} == set(topics.KINDS)


def test_related_topics_and_categories_exist():
    for topic in topics.CATALOG:
        assert set(topic["related"]) <= IDS, topic["id"]
        assert topic["id"] not in topic["related"]
        categories = {t["id"] for t in topics.CATALOG if t["kind"] == "category"}
        assert set(topic["categories"]) <= categories, topic["id"]


def test_the_categories_rumi_fetches_are_topics_with_areas_nearby():
    # ADR 0042's daily categories: a paper's primary category is a topic id as it is.
    for code in ("cs.CL", "cs.LG", "cs.AI", "cs.IR", "stat.ML"):
        topic = next(t for t in topics.CATALOG if t["id"] == code)
        assert topic["kind"] == "category"
        assert topic["related"], code  # filled in from the areas found in it


def test_hot_ranks_are_unique_within_a_kind():
    for kind in topics.KINDS:
        ranks = [t["hot"] for t in topics.CATALOG if t["kind"] == kind and t["hot"]]
        assert len(ranks) == len(set(ranks)), kind


def test_category_names_leave_the_code_to_the_id():
    # The screens show the code next to the name; the profile text uses the name alone.
    for topic in topics.CATALOG:
        if topic["kind"] == "category":
            assert topic["id"] not in topic["name"]
