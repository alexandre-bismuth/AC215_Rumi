from datetime import UTC, date, datetime

import pytest
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.links import (
    link_post,
    normalize_title,
    paper_ids_in_text,
    paper_ids_in_urls,
    plain_text,
    recent_papers,
)
from rumi_common.manifest import Run
from rumi_common.schemas import Item

PAPERS = {
    "arxiv:2610.00001": "Self-Evolving Agent Harness",
    "arxiv:2610.00002": "Long-Context Retrieval without Positional Embeddings",
    "arxiv:2610.00003": "Scaling Laws Revisited",
}


@pytest.mark.parametrize(
    "url",
    [
        "https://arxiv.org/abs/2610.13252",
        "https://arxiv.org/abs/2610.13252v2",
        "http://www.arxiv.org/pdf/2610.13252v1.pdf",
        "https://export.arxiv.org/html/2610.13252",
        "https://www.alphaxiv.org/overview/2610.13252",
        "https://huggingface.co/papers/2610.13252",
    ],
)
def test_every_paper_url_form_gives_the_paper_without_its_version(url):
    assert paper_ids_in_urls(url) == {"arxiv:2610.13252"}


@pytest.mark.parametrize(
    "url",
    ["https://huggingface.co/blog/reflection-beam", "https://github.com/a/b", "", None],
)
def test_other_urls_give_no_paper(url):
    assert paper_ids_in_urls(url) == set()


def test_a_named_id_counts_but_a_bare_number_only_if_it_is_ours():
    known = {"arxiv:2610.00001"}
    assert paper_ids_in_text("see arXiv: 2610.55555", known) == {"arxiv:2610.55555"}
    assert paper_ids_in_text("version 2610.55555 of the app", known) == set()
    assert paper_ids_in_text("our 2610.00001v3 paper", known) == {"arxiv:2610.00001"}


def test_normalize_title_drops_brackets_latex_and_punctuation():
    assert normalize_title("$O(n)$ Attention, Finally! [pdf] (2026)") == "attention finally"


def test_plain_text_drops_tags_and_decodes_entities():
    assert plain_text("<p>See <i>this</i> &amp; that</p>") == " See  this  & that "
    assert plain_text(None) == ""


def test_a_url_link_is_certain():
    found = link_post(
        "Self-Evolving Agent Harness", "", ["https://arxiv.org/abs/2610.00001"], PAPERS
    )
    assert found == [("arxiv:2610.00001", "url", 1.0)]


def test_a_url_can_name_a_paper_we_dont_have():
    found = link_post("Something", "", ["https://arxiv.org/abs/2604.16477"], PAPERS)
    assert found == [("arxiv:2604.16477", "url", 1.0)]


def test_a_link_in_the_posts_html_counts_as_a_url():
    html = 'Read <a href="https://arxiv.org/abs/2610.00001">the paper</a>'
    assert link_post("A blog post", plain_text(html), [None, html], PAPERS) == [
        ("arxiv:2610.00001", "url", 1.0)
    ]


def test_an_id_in_the_text_links_it():
    found = link_post("Thoughts?", "Is arXiv:2610.00002 legit?", [], PAPERS)
    assert found == [("arxiv:2610.00002", "id_in_text", 1.0)]


def test_a_title_match_has_its_similarity_as_confidence():
    title = "Long-Context Retrieval Without Positional Embeddings [pdf]"
    assert link_post(title, "", [], PAPERS) == [("arxiv:2610.00002", "title", 1.0)]
    near = "Long-Context Retrieval without Positional Embedding"
    [(item_id, method, confidence)] = link_post(near, "", [], PAPERS)
    assert (item_id, method) == ("arxiv:2610.00002", "title") and 0.95 <= confidence < 1


def test_a_short_title_never_matches_by_title():
    assert link_post("Scaling Laws Revisited", "", [], PAPERS) == []


def test_a_url_link_beats_a_title_link_to_the_same_paper():
    title = "Self-Evolving Agent Harness, a long read for you"
    found = link_post(title, "", ["https://arxiv.org/abs/2610.00001"], PAPERS)
    assert found == [("arxiv:2610.00001", "url", 1.0)]


def test_an_unrelated_post_links_nothing():
    assert link_post("A new text editor", "", ["https://example.com"], PAPERS) == []


def paper(item_id: str, title: str) -> Item:
    now = datetime(2026, 10, 9, tzinfo=UTC)
    return Item(item_id=item_id, kind="paper", source="arxiv", title=title, text="An abstract.",
                url="https://arxiv.org", published_at=now, ingested_at=now, run_id="r")  # fmt: skip


def test_recent_papers_reads_the_day_and_the_days_before_and_records_them():
    day = date(2026, 10, 9)
    write_jsonl(paths.items_file("arxiv", day), [paper("arxiv:1", "Today's")])
    write_jsonl(paths.items_file("arxiv", date(2026, 10, 7)), [paper("arxiv:2", "Two days ago")])
    write_jsonl(paths.items_file("arxiv", date(2026, 10, 6)), [paper("arxiv:3", "Too old")])
    run = Run("test", params={})
    # 10/08 has no file: a day without papers is skipped.
    assert recent_papers(day, 2, run) == {"arxiv:1": "Today's", "arxiv:2": "Two days ago"}
    assert [i["path"] for i in run.inputs] == [
        "normalized/items/arxiv/2026-10-09.jsonl",
        "normalized/items/arxiv/2026-10-07.jsonl",
    ]
