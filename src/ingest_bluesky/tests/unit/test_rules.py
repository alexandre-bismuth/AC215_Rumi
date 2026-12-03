"""Which papers a post is about, and which posts are left out (rules.py)."""

import pytest
from fake import post, profile
from rules import (
    MAX_ID,
    SAFE_ID,
    automated,
    left_out,
    link_bluesky_post,
    own_words,
    paper_link,
    post_id,
)

PAPERS = {
    "arxiv:2610.00001": "Folding Sparse Lattices: Fast, Exact Tiling of Small Graphs",
    "arxiv:2610.00002": "Counting Moss Spores without Microscopes",
}
TITLE = PAPERS["arxiv:2610.00001"]
READ = "2026-10-13T08:00:00+00:00"
COMMENT = "The ablation in section 4 is what convinced me."


def test_a_link_shown_cut_is_found_by_its_target():
    p = post(1, "Nice work: arxiv.org/abs/2610.0...", facets=["https://arxiv.org/abs/2610.00001v2"])
    assert link_bluesky_post(p, PAPERS) == [("arxiv:2610.00001", "url", 1.0)]


def test_a_link_card_links_it():
    p = post(1, "Worth a read", card={"uri": "https://alphaxiv.org/abs/2610.00002"})
    assert link_bluesky_post(p, PAPERS) == [("arxiv:2610.00002", "url", 1.0)]


def test_an_id_in_the_card_description_links_it():
    card = {"uri": "https://blog.example.test/tiling", "description": "On arXiv:2610.00001"}
    assert link_bluesky_post(post(1, "My notes", card=card), PAPERS) == [
        ("arxiv:2610.00001", "id_in_text", 1.0)
    ]


def test_links_come_surest_first_then_by_id():
    text = "Both: 2610.00002 and https://arxiv.org/abs/2610.00001"
    many = {f"arxiv:2610.0000{n}": f"Paper {n}" for n in range(1, 6)}
    p = post(1, text, facets=[f"https://arxiv.org/abs/2610.0000{n}" for n in (5, 3, 1)])
    assert [link[0] for link in link_bluesky_post(p, many)] == [
        "arxiv:2610.00001",
        "arxiv:2610.00003",
        "arxiv:2610.00005",
        "arxiv:2610.00002",
    ]


def test_a_paper_that_is_not_ours_is_dropped():
    assert link_bluesky_post(post(1, "Great https://arxiv.org/abs/2610.99999"), PAPERS) == []


def test_a_title_alone_links_nothing():
    """A post has no title: a text equal to a paper's title is not a title match."""
    assert link_bluesky_post(post(1, PAPERS["arxiv:2610.00002"]), PAPERS) == []


@pytest.mark.parametrize(
    "text, words",
    [
        ("Wow\narxiv.org/abs/2610.00001", 1),
        (f"{TITLE} https://arxiv.org/abs/2610.00001 #AI #Graphs", 0),
        ("arxiv.org/abs/2610.00001\nnew tiling paper from Lund", 2),
        ("This week I met the first author at @lab.example.test, brilliant!", 8),
        ("这篇论文的消融实验很有说服力 arxiv.org/abs/2610.00001", 7),  # 14 characters
        ("論文 arxiv.org/abs/2610.00001", 1),
        ("", 0),
    ],
)
def test_own_words_leave_out_links_tags_and_the_title(text, words):
    assert own_words(text, [TITLE]) == words


def keep(**fields):
    return post(1, **({"text": COMMENT} | fields)) | {"fetched_at": READ}


def test_a_person_with_something_to_say_is_kept():
    assert left_out(keep(), profile("did:plc:author1", "reader.example.test"), [TITLE]) is None


@pytest.mark.parametrize(
    "fields, account, reason",
    [
        ({"author_labels": ["!no-unauthenticated"]}, {}, "hidden"),
        ({"labels": ["porn"]}, {}, "hidden"),
        ({}, None, "hidden"),  # no profile: deleted or taken down
        ({"author_labels": ["bot"]}, {}, "automated"),
        ({}, {"description": "Automated updates from public feeds"}, "automated"),
        ({}, {"description": "I'm a bot surveying the literature."}, "automated"),
        ({}, {"description": "source: export.arxiv.org/rss/cs.XX"}, "automated"),
        ({"handle": "listing-bot.example.test"}, {}, "automated"),
        ({}, {"posts": 60 * 700}, "automated"),  # 60 a day since 2025-01-01
        ({"text": f"{TITLE} https://arxiv.org/abs/2610.00001"}, {}, "bare_link"),
    ],
)
def test_what_is_left_out(fields, account, reason):
    p = keep(**fields)
    prof = {} if account is None else profile("did:plc:author1", p["author"]["handle"])
    if account:
        prof["description"] = account.get("description", "")
        prof["postsCount"] = account.get("posts", prof["postsCount"])
    assert left_out(p, prof, [TITLE]) == reason


@pytest.mark.parametrize(
    "bio",
    [
        "RSS 2026 area chair",
        "Working on automated reasoning and theorem proving",
        "🤖 Robotics PhD",
        "Not a bot.",
        "I study social bots",
        "I'm a bot researcher at a lab",
        "Building a bot for my group's reading list",
    ],
)
def test_a_person_whose_bio_mentions_bots_is_not_automated(bio):
    account = profile("did:plc:author1", "reader.example.test", description=bio)
    assert not automated(keep(), account)


@pytest.mark.parametrize("label", ["bridged-from-bridgy-fed-activitypub", "pet"])
def test_a_harmless_label_hides_nothing(label):
    p = keep(author_labels=[label])
    assert left_out(p, profile("did:plc:author1", "reader.example.test"), [TITLE]) is None


def test_a_new_account_with_a_long_thread_is_not_a_feed():
    account = profile("did:plc:author1", "reader.example.test", posts=40)
    account["createdAt"] = "2026-10-12T00:00:00.000Z"  # a day old: 40 posts, one thread
    assert not automated(keep(), account)


def test_an_account_of_unknown_age_is_not_a_feed():
    account = profile("did:plc:author1", "reader.example.test", posts=50_000)
    del account["createdAt"]
    assert not automated(keep(), account)


def test_the_papers_own_link_is_kept_else_its_arxiv_page():
    alphaxiv = post(1, "See", card={"uri": "https://alphaxiv.org/abs/2610.00002"})
    assert paper_link(alphaxiv, "arxiv:2610.00002") == "https://alphaxiv.org/abs/2610.00002"
    review = post(2, "Review of 2610.00002", card={"uri": "https://review.example.test/2610.00002"})
    assert paper_link(review, "arxiv:2610.00002") == "https://arxiv.org/abs/2610.00002"


@pytest.mark.parametrize(
    "uri, expected",
    [
        ("at://did:plc:abc234/app.bsky.feed.post/3mxpost7", "bluesky:plc-abc234-3mxpost7"),
        (
            "at://did:web:lab.example.test/app.bsky.feed.post/3mx1",
            "bluesky:web-lab.example.test-3mx1",
        ),
        ("at://did:web:localhost%3A8080/app.bsky.feed.post/3mx1", None),  # a port
        ("at://did:plc:abc234/app.bsky.feed.post/self~1:a", None),  # an odd record key
        (f"at://did:web:{'long.' * 30}test/app.bsky.feed.post/3mx1", None),  # too long
    ],
)
def test_an_id_fits_the_apps_rule_for_any_account(uri, expected):
    item_id = post_id(uri)
    assert SAFE_ID.fullmatch(item_id) and len(item_id) <= MAX_ID
    if expected:
        assert item_id == expected
    else:
        assert item_id.startswith("bluesky:h-") and post_id(uri) == item_id
