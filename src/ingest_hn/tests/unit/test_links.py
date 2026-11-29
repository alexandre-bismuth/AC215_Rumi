import pytest
from links import link_story, normalize_title, paper_ids_in_text, paper_ids_in_urls

PAPERS = {
    "2610.00001": "Self-Evolving Agent Harness",
    "2610.00002": "Long-Context Retrieval without Positional Embeddings",
    "2610.00003": "Scaling Laws Revisited",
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
def test_every_paper_url_form_gives_the_id_without_its_version(url):
    assert paper_ids_in_urls(url) == {"2610.13252"}


@pytest.mark.parametrize(
    "url",
    ["https://huggingface.co/blog/reflection-beam", "https://github.com/a/b", "", None],
)
def test_other_urls_give_no_paper(url):
    assert paper_ids_in_urls(url) == set()


def test_a_named_id_counts_but_a_bare_number_only_if_it_is_ours():
    known = {"2610.00001"}
    assert paper_ids_in_text("see arXiv: 2610.55555", known) == {"2610.55555"}
    assert paper_ids_in_text("version 2610.55555 of the app", known) == set()
    assert paper_ids_in_text("our 2610.00001v3 paper", known) == {"2610.00001"}


def test_normalize_title_drops_prefixes_brackets_latex_and_punctuation():
    assert (
        normalize_title("Show HN: $O(n)$ Attention, Finally! [pdf] (2026)") == "attention finally"
    )


def test_a_url_link_is_certain():
    story = {"title": "Self-Evolving Agent Harness", "url": "https://arxiv.org/abs/2610.00001"}
    assert link_story(story, PAPERS) == [("2610.00001", "url", 1.0)]


def test_a_url_can_name_a_paper_we_dont_have():
    story = {"title": "Something", "url": "https://arxiv.org/abs/2604.16477"}
    assert link_story(story, PAPERS) == [("2604.16477", "url", 1.0)]


def test_an_id_in_the_story_text_links_it():
    story = {"title": "Ask HN: thoughts?", "url": None, "story_text": "Is arXiv:2610.00002 legit?"}
    assert link_story(story, PAPERS) == [("2610.00002", "id_in_text", 1.0)]


def test_a_title_match_has_its_similarity_as_confidence():
    story = {"title": "Long-Context Retrieval Without Positional Embeddings [pdf]", "url": None}
    assert link_story(story, PAPERS) == [("2610.00002", "title", 1.0)]
    near = {"title": "Long-Context Retrieval without Positional Embedding", "url": None}
    [(arxiv_id, method, confidence)] = link_story(near, PAPERS)
    assert (arxiv_id, method) == ("2610.00002", "title") and 0.95 <= confidence < 1


def test_a_short_title_never_matches_by_title():
    assert link_story({"title": "Scaling Laws Revisited", "url": None}, PAPERS) == []


def test_a_url_link_beats_a_title_link_to_the_same_paper():
    story = {
        "title": "Self-Evolving Agent Harness, a long read for you",
        "url": "https://arxiv.org/abs/2610.00001",
    }
    assert link_story(story, PAPERS) == [("2610.00001", "url", 1.0)]


def test_an_unrelated_story_links_nothing():
    assert (
        link_story({"title": "Show HN: A new text editor", "url": "https://example.com"}, PAPERS)
        == []
    )
