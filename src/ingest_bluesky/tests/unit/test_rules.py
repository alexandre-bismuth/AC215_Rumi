"""Which papers a post is about, and which posts are left out (main.py)."""

from datetime import UTC, datetime

import pytest
from fake import post, profile
from main import left_out, link_bluesky_post, own_words, paper_link, to_item

PAPERS = {
    "arxiv:2610.00001": "Next-Concept Modeling: Fast, Parallel Coarse-to-Fine Text Generation",
    "arxiv:2610.00002": "Long-Context Retrieval without Positional Embeddings",
}
TITLE = PAPERS["arxiv:2610.00001"]
READ = "2026-10-13T08:00:00+00:00"


def test_a_link_shown_cut_is_found_by_its_target():
    p = post(1, "Nice work: arxiv.org/abs/2610.0...", facets=["https://arxiv.org/abs/2610.00001v2"])
    assert link_bluesky_post(p, PAPERS) == [("arxiv:2610.00001", "url", 1.0)]


def test_a_link_card_links_it():
    p = post(1, "Worth a read", card={"uri": "https://alphaxiv.org/abs/2610.00002"})
    assert link_bluesky_post(p, PAPERS) == [("arxiv:2610.00002", "url", 1.0)]


def test_an_id_in_the_card_description_links_it():
    card = {"uri": "https://blog.example.test/ncm", "description": "On arXiv:2610.00001"}
    assert link_bluesky_post(post(1, "My notes", card=card), PAPERS) == [
        ("arxiv:2610.00001", "id_in_text", 1.0)
    ]


def test_a_paper_that_is_not_ours_is_dropped():
    p = post(1, "Great paper https://arxiv.org/abs/2610.99999")
    assert link_bluesky_post(p, PAPERS) == []


def test_a_title_alone_links_nothing():
    """A post has no title: a text equal to a paper's title is not a title match."""
    assert link_bluesky_post(post(1, PAPERS["arxiv:2610.00002"]), PAPERS) == []


@pytest.mark.parametrize(
    "text, words",
    [
        ("NCM\narxiv.org/abs/2610.00001", 1),
        (f"{TITLE} https://arxiv.org/abs/2610.00001 #AI #NLP", 0),
        ("arxiv.org/abs/2610.00001\nStanford next concept modelling paper", 2),
        ("This week I met the first author at @lab.example.test, brilliant!", 8),
        ("", 0),
    ],
)
def test_own_words_leave_out_links_tags_and_the_title(text, words):
    assert own_words(text, [TITLE]) == words


def test_a_person_with_something_to_say_is_kept():
    p = post(1, "The ablation in section 4 is what convinced me.") | {"fetched_at": READ}
    assert left_out(p, profile("did:plc:author1", "reader.example.test"), [TITLE]) is None


@pytest.mark.parametrize(
    "changes, account, reason",
    [
        ({"author_labels": ["!no-unauthenticated"]}, {}, "hidden"),
        ({"labels": ["spam"]}, {}, "hidden"),
        ({}, None, "hidden"),  # no profile: deleted or taken down
        ({"author_labels": ["bot"]}, {}, "automated"),
        ({}, {"description": "Automated updates from public feeds"}, "automated"),
        ({"handle": "cscl-bot.example.test"}, {}, "automated"),
        ({}, {"posts": 20 * 700}, "automated"),  # 20 a day since 2025-01-01
        ({"text": f"{TITLE} https://arxiv.org/abs/2610.00001"}, {}, "bare_link"),
    ],
)
def test_what_is_left_out(changes, account, reason):
    fields = {"text": "The ablation in section 4 is what convinced me."} | changes
    p = post(1, **fields) | {"fetched_at": READ}
    prof = None if account is None else profile("did:plc:author1", p["author"]["handle"])
    if account:
        prof |= {k: v for k, v in account.items() if k == "description"}
        prof["postsCount"] = account.get("posts", prof["postsCount"])
    assert left_out(p, prof or {}, [TITLE]) == reason


def test_an_account_of_unknown_age_is_not_called_a_feed():
    p = post(1, "The ablation in section 4 is what convinced me.") | {"fetched_at": READ}
    account = profile("did:plc:author1", "reader.example.test", posts=5000)
    del account["createdAt"]
    assert left_out(p, account, [TITLE]) is None


def test_the_papers_own_link_is_kept_else_its_arxiv_page():
    alphaxiv = post(1, "See", card={"uri": "https://alphaxiv.org/abs/2610.00002"})
    assert paper_link(alphaxiv, "arxiv:2610.00002") == "https://alphaxiv.org/abs/2610.00002"
    review = post(2, "Review of 2610.00002", card={"uri": "https://review.example.test/2610.00002"})
    assert paper_link(review, "arxiv:2610.00002") == "https://arxiv.org/abs/2610.00002"


def test_an_item_names_the_account_and_the_post():
    p = post(7, "Good read") | {"fetched_at": READ}
    item = to_item(p, "https://arxiv.org/abs/2610.00001", "run", datetime.now(UTC))
    assert item.item_id == "bluesky:plc-author7-3mxpost7"
    assert item.details.discussion_url == "https://bsky.app/profile/did:plc:author7/post/3mxpost7"
    assert (item.title, item.text, item.url) == (
        "",
        "Good read",
        "https://arxiv.org/abs/2610.00001",
    )
    assert (item.details.author, item.details.points, item.details.comments) == (
        "reader.example.test",
        2,
        1,
    )
