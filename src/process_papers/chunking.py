"""Cut a DoclingDocument into Chunks, the passages Retrieval embeds and searches.

Docling's HybridChunker follows the document structure (sections, paragraphs, tables):
it splits pieces that are too long and merges small neighbours of the same section, so
each chunk fits MAX_TOKENS of the embedding model's own tokenizer. Settings are
"option A" of our chunking comparison: at most 512 tokens with a context prefix.
"""

import re

from docling_core.transforms.chunker.hierarchical_chunker import (
    ChunkingDocSerializer,
    ChunkingSerializerProvider,
)
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.transforms.serializer.markdown import MarkdownTableSerializer
from docling_core.types.doc import DocItemLabel, DoclingDocument
from rumi_common.schemas import Chunk, Item

# The tokenizer of the model Retrieval embeds with, pinned so token counts never drift.
EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MAX_TOKENS = 512
# Tokens kept free for the section path in the prefix. For tables the chunker counts only
# the table text, so without this room 200 of 1,303 chunks went over 512. The longest
# path in our first 20 papers was 46 tokens.
PATH_ALLOWANCE = 48
# The least room a chunk's own text gets, even under a very long title (over ~330 tokens): the
# embedded text then passes MAX_TOKENS, and embed cuts its end, rather than the run crashing.
MIN_BUDGET = 128
# Sections left out (references); appendices are kept.
DROP_SECTIONS = ("references", "bibliography")
# Fewer letters and digits than this mean nothing alone: on 2026-10-09, 24 of 10,197 chunks
# were split-off citation tails ("Di et al. (2019)\n.") or leftovers ("#1 #1 #1 #1").
MIN_WORD_CHARS = 20


def load_tokenizer() -> HuggingFaceTokenizer:
    return HuggingFaceTokenizer.from_pretrained(
        model_name=EMBEDDING_MODEL, revision=EMBEDDING_REVISION, max_tokens=MAX_TOKENS
    )


class MarkdownTables(ChunkingSerializerProvider):
    """Tables as Markdown, not Docling's default "row, column = value" sentences,
    which repeated the header in every cell."""

    def get_serializer(self, doc):
        return ChunkingDocSerializer(doc=doc, table_serializer=MarkdownTableSerializer())


def clean_text(text: str) -> str:
    """In-page links "[Xie et al. [2026]](#bib.bib22)" -> "Xie et al. [2026]".

    Their target is only an anchor inside the arXiv page, and LaTeXML also splits the
    brackets over lines ("[\\n22\\n]").
    """
    text = re.sub(r"\[((?:[^\[\]]|\[[^\]]*\])*)\]\(#[^)]*\)", r"\1", text)
    text = re.sub(
        r"\[([^\[\]]*)\]",  # nothing nested inside, so each "[" is scanned once (no ReDoS)
        lambda m: m[0] if "\n" in m[1].strip() else f"[{m[1].strip()}]",
        text,
    )
    return re.sub(r"[ \t]+", " ", text).strip()


def mentioned_figures(text: str, available: set[int]) -> list[int]:
    """Figure numbers the text mentions ("Figure 3", "Fig. 3"), if the paper has them."""
    numbers = {int(n) for n in re.findall(r"\bFig(?:ure|\.)\s*(\d+)", text)}
    return sorted(numbers & available)


def chunk_document(
    doc: DoclingDocument,
    item: Item,
    tokenizer: HuggingFaceTokenizer,
    figure_numbers: set[int],
    run_id: str,
) -> list[Chunk]:
    # Room for the prefix "<title> > " and the section path (see PATH_ALLOWANCE).
    budget = MAX_TOKENS - tokenizer.count_tokens(item.title + " > ") - PATH_ALLOWANCE
    budget = max(budget, MIN_BUDGET)
    chunker = HybridChunker(
        tokenizer=HuggingFaceTokenizer(tokenizer=tokenizer.tokenizer, max_tokens=budget),
        merge_peers=True,  # join small neighbouring paragraphs of the same section
        serializer_provider=MarkdownTables(),
    )
    # The title as Docling read it from the document; we prefix the clean API title instead.
    doc_title = next((t.text for t in doc.texts if t.label == DocItemLabel.TITLE), None)

    chunks, seen = [], set()
    for piece in chunker.chunk(doc):
        path = [h for h in (piece.meta.headings or []) if h != doc_title]
        text = clean_text(piece.text)
        if any(h.strip().lower().endswith(DROP_SECTIONS) for h in path):
            continue
        # Too short, or the same text again: the pieces of a long table repeat its header,
        # and 31 chunks of 2026-10-09 were exact copies of another chunk of their paper.
        if len(re.findall(r"\w", text)) < MIN_WORD_CHARS or text in seen:
            continue
        seen.add(text)
        # A passage alone ("We use 3 seeds…") often doesn't say which paper or section
        # it is from, so the embedded text starts with "<title> > <section path>".
        text_for_embedding = " > ".join([item.title, *path]) + "\n" + text
        ord_ = len(chunks)
        chunks.append(
            Chunk(
                chunk_id=f"{item.item_id}#c{ord_:04d}",
                item_id=item.item_id,
                ord=ord_,
                section_path=path,
                text=text,
                text_for_embedding=text_for_embedding,
                n_tokens=tokenizer.count_tokens(text_for_embedding),
                figure_ids=[
                    f"{item.item_id}#fig{n}" for n in mentioned_figures(text, figure_numbers)
                ],
                run_id=run_id,
            )
        )
    return chunks
