"""The records that pipeline steps exchange, one per line in the JSONL files under data/.

Every step depends on these, so change them in a reviewed pull request. Bump SCHEMA_VERSION
when a change makes existing files unreadable.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"

# The kinds of item with a page of their own, which index loads to be ranked and searched:
# papers (ingest_papers) and announcements (ingest_announcements). Every other kind is a post: a
# pointer to such an item (a Hacker News story about a paper), which load_posts loads.
STANDALONE_KINDS = {"paper", "announcement"}


class Record(BaseModel):
    # An unknown field is an error, so typos fail loudly instead of being dropped.
    model_config = ConfigDict(extra="forbid")


class PipelineRecord(Record):
    run_id: str  # the step run that wrote this record: see data/manifests/<step>/<run_id>.json
    schema_version: str = SCHEMA_VERSION


class PaperDetails(Record):
    authors: list[str]
    categories: list[str]  # e.g. ["cs.CL", "cs.LG"]
    primary_category: str
    version: int  # the arXiv version we fetched (1 = v1)
    updated_at: datetime  # when that version was submitted
    fulltext_format: Literal["html", "pdf"] | None  # None when no full text was found
    license: str | None  # None when the source doesn't state it


class PostDetails(Record):
    """A post about papers on any site: a Hacker News story, a blog post, a review. None where
    the site has no such thing (a blog post has no points) or doesn't say."""

    author: str | None
    points: int | None  # upvotes when we fetched it; they keep growing for a day or two
    comments: int | None
    discussion_url: str  # the post's own page, e.g. https://news.ycombinator.com/item?id=1
    fetched_at: datetime  # when points and comments were read


class AnnouncementDetails(Record):
    """What a lab's announcement is, as ingest_announcements typed it: a prior for ranking."""

    type: Literal["release", "research", "policy"]


class Item(PipelineRecord):
    """Anything we can show: papers and announcements, which have their own page, and the posts
    about them from any site."""

    item_id: str = Field(pattern=r"^[a-z]+:\S+$")  # "<source>:<id>", e.g. "arxiv:2610.13672"
    # paper, announcement (a lab's or a company's): standalone. The others are posts.
    kind: Literal["paper", "announcement", "review", "post", "comment", "webpage"]
    source: str  # e.g. "arxiv"
    title: str
    text: str  # the abstract, for a paper
    url: str
    published_at: datetime
    ingested_at: datetime
    # PaperDetails for papers, AnnouncementDetails for announcements, PostDetails for posts.
    details: PaperDetails | AnnouncementDetails | PostDetails | None = None


class Chunk(PipelineRecord):
    """A passage of an item's full text: the unit we embed and search."""

    chunk_id: str  # "<item_id>#c0007": the item id plus the position
    item_id: str
    ord: int  # position in the item, from 0
    section_path: list[str]  # e.g. ["6 Experiments", "6.2 Main results"]
    text: str  # the passage as shown to users
    text_for_embedding: str  # what gets embedded: "<title> > <section path>\n<text>"
    n_tokens: int  # tokens in text_for_embedding, counted by the embedding model's tokenizer
    figure_ids: list[str] = []  # figures the passage mentions


class Figure(PipelineRecord):
    """A numbered figure of a paper. At least one of url and path is set."""

    figure_id: str  # "<item_id>#fig3"
    item_id: str
    caption: str | None
    url: str | None = None  # the image on arXiv; None for figures drawn inside the HTML or the PDF
    path: str | None = None  # our copy of the image, relative to the data folder


class ItemLink(PipelineRecord):
    """An edge between two items, e.g. a post that discusses a paper or an announcement. Linking
    is its own step, re-run and scored on its own, so each link records how it was found."""

    src_item: str  # e.g. "hn:41234567"
    dst_item: str  # e.g. "arxiv:2610.13672"
    relation: Literal["discusses", "reviews", "replies_to", "links_to", "same_as"]
    # url: the post links to the paper; id_in_text: its text names the paper's id; title: the post's
    # title matches the paper's; native: the source says so (an OpenReview review).
    method: Literal["url", "id_in_text", "title", "native"]
    # 1 for url, id_in_text and native; for title, the titles' similarity (0.95 to 1).
    confidence: float = Field(ge=0, le=1)
