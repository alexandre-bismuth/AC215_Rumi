from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from rumi_common.jsonl import read_jsonl, write_jsonl
from rumi_common.schemas import AnnouncementDetails, Item, ItemLink, PaperDetails, PostDetails

NOW = datetime(2026, 10, 9, tzinfo=UTC)


def make_item(**changes) -> Item:
    fields = {
        "item_id": "arxiv:2610.00001",
        "kind": "paper",
        "source": "arxiv",
        "title": "A paper",
        "text": "An abstract.",
        "url": "https://arxiv.org/abs/2610.00001",
        "published_at": NOW,
        "ingested_at": NOW,
        "run_id": "ingest_papers-20261009T000000Z",
    }
    return Item(**(fields | changes))


def test_items_survive_a_round_trip_through_a_file(data_dir):
    items = [make_item(), make_item(item_id="arxiv:2610.00002")]
    write_jsonl(data_dir / "items.jsonl", items)
    assert read_jsonl(data_dir / "items.jsonl", Item) == items


def test_a_misspelled_field_is_an_error():
    with pytest.raises(ValidationError):
        make_item(titel="A paper")


def test_an_item_id_needs_its_source():
    with pytest.raises(ValidationError):
        make_item(item_id="2610.00001")


def test_a_post_keeps_its_post_details(data_dir):
    details = PostDetails(author="pg", points=42, comments=7,
                          discussion_url="https://news.ycombinator.com/item?id=1", fetched_at=NOW)  # fmt: skip
    post = make_item(item_id="hn:1", kind="post", source="hn", details=details)
    write_jsonl(data_dir / "posts.jsonl", [post])
    [read] = read_jsonl(data_dir / "posts.jsonl", Item)
    assert isinstance(read.details, PostDetails) and read.details.points == 42


def test_a_post_from_a_site_without_points_says_none():
    # A review: no points, no comments, an anonymous author. The fields must still be given.
    review = PostDetails(author=None, points=None, comments=None, fetched_at=NOW,
                         discussion_url="https://reviews.example.com/1")  # fmt: skip
    assert make_item(item_id="reviews:1", kind="review", details=review).details.points is None
    with pytest.raises(ValidationError):
        PostDetails(discussion_url="https://reviews.example.com/1", fetched_at=NOW)


def test_a_paper_keeps_its_paper_details():
    details = PaperDetails(authors=["A"], categories=["cs.CL"], primary_category="cs.CL", version=1,
                           updated_at=NOW, fulltext_format="html", license=None)  # fmt: skip
    assert isinstance(make_item(details=details).details, PaperDetails)


def test_an_announcement_keeps_its_type(data_dir):
    news = make_item(item_id="openai:gpt-6", kind="announcement", source="openai",
                     details=AnnouncementDetails(type="release"))  # fmt: skip
    write_jsonl(data_dir / "news.jsonl", [news])
    [read] = read_jsonl(data_dir / "news.jsonl", Item)
    assert isinstance(read.details, AnnouncementDetails) and read.details.type == "release"
    with pytest.raises(ValidationError):
        AnnouncementDetails(type="customer_story")


def make_link(**changes) -> ItemLink:
    fields = {"src_item": "hn:1", "dst_item": "arxiv:2610.00001", "relation": "discusses",
              "method": "url", "confidence": 1.0, "run_id": "ingest_hn-20261009T000000Z"}  # fmt: skip
    return ItemLink(**(fields | changes))


def test_links_survive_a_round_trip_through_a_file(data_dir):
    links = [make_link(), make_link(method="title", confidence=0.97)]
    write_jsonl(data_dir / "links.jsonl", links)
    assert read_jsonl(data_dir / "links.jsonl", ItemLink) == links


@pytest.mark.parametrize("bad", [{"relation": "likes"}, {"method": "guess"}, {"confidence": 1.5}])
def test_a_link_rejects_unknown_values(bad):
    with pytest.raises(ValidationError):
        make_link(**bad)
