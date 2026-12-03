"""A story given to the shared linker (rumi_common/links.py, which has the rules' own tests)."""

from main import link_story

PAPERS = {
    "arxiv:2610.00001": "Self-Evolving Agent Harness",
    "arxiv:2610.00002": "Long-Context Retrieval without Positional Embeddings",
}


def test_a_story_links_by_its_url():
    story = {"title": "Self-Evolving Agent Harness", "url": "https://arxiv.org/abs/2610.00001"}
    assert link_story(story, PAPERS) == [("arxiv:2610.00001", "url", 1.0)]


def test_an_id_in_the_story_text_links_it():
    story = {"title": "Ask HN: thoughts?", "url": None, "story_text": "Is arXiv:2610.00002 legit?"}
    assert link_story(story, PAPERS) == [("arxiv:2610.00002", "id_in_text", 1.0)]


def test_a_link_in_the_story_text_links_it():
    text = 'See <a href="https://arxiv.org/abs/2610.00001">this</a>'
    story = {"title": "Ask HN: thoughts?", "url": None, "story_text": text}
    assert link_story(story, PAPERS) == [("arxiv:2610.00001", "url", 1.0)]


def test_show_hn_is_not_part_of_the_title():
    story = {"title": "Show HN: Long-Context Retrieval without Positional Embeddings", "url": None}
    assert link_story(story, PAPERS) == [("arxiv:2610.00002", "title", 1.0)]


def test_an_unrelated_story_links_nothing():
    story = {"title": "Show HN: A new text editor", "url": "https://example.com"}
    assert link_story(story, PAPERS) == []
