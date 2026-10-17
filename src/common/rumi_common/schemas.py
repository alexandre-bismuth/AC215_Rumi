"""The records that pipeline steps exchange, one per line in the JSONL files under data/.

Every step depends on these, so change them in a reviewed pull request. Bump SCHEMA_VERSION
when a change makes existing files unreadable.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "1"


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


class Item(PipelineRecord):
    """Anything we can recommend. Only papers exist in MS2; posts and reviews come in MS4."""

    item_id: str = Field(pattern=r"^[a-z]+:\S+$")  # "<source>:<id>", e.g. "arxiv:2610.13672"
    kind: Literal["paper", "review", "post", "comment", "webpage"]
    source: str  # e.g. "arxiv"
    title: str
    text: str  # the abstract, for a paper
    url: str
    published_at: datetime
    ingested_at: datetime
    details: PaperDetails | None = None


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
