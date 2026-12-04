"""Cut a post's sections into Chunks, the passages index embeds and the chat searches.

The same budget as a paper's chunks (process_papers): at most MAX_TOKENS of the embedding
model's own tokenizer for "<title> > <section path>\\n<text>". Neighbouring paragraphs of a
section are joined up to the budget; a paragraph over it is cut between sentences, and a sentence
over it between words.
"""

import re

from extract import Section
from rumi_common.schemas import Chunk, Item

# The tokenizer of the model index embeds with, pinned as in process_papers.
EMBEDDING_MODEL = "Qwen/Qwen3-Embedding-0.6B"
EMBEDDING_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"
MAX_TOKENS = 512
PATH_ALLOWANCE = 48  # tokens kept for the section path, as in process_papers
MIN_BUDGET = 128  # the least room a chunk's text gets, even under a very long title
MIN_WORD_CHARS = 20  # fewer letters and digits than this mean nothing alone ("Learn more")
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class Tokenizer:
    """Counts tokens as the embedding model does (no special tokens), like process_papers."""

    def __init__(self):
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer as HFTokenizer

        path = hf_hub_download(EMBEDDING_MODEL, "tokenizer.json", revision=EMBEDDING_REVISION)
        self.tokenizer = HFTokenizer.from_file(path)

    def count(self, text: str) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=False).ids)


def pieces(text: str, budget: int, count) -> list[str]:
    """`text` cut into pieces of at most `budget` tokens: between sentences, else words."""
    if count(text) <= budget:
        return [text]
    out, current = [], ""
    units = SENTENCE_END.split(text)
    if len(units) == 1:
        units = text.split(" ")
        if len(units) == 1:
            return [text]  # one unbroken word: embed cuts its end
    for unit in units:
        joined = f"{current} {unit}".strip()
        if current and count(joined) > budget:
            out.extend(pieces(current, budget, count))
            current = unit
        else:
            current = joined
    out.extend(pieces(current, budget, count))  # a single long sentence: cut between words
    return out


def chunk_post(item: Item, parts: list[Section], count, run_id: str) -> list[Chunk]:
    """The post's chunks, in order. A chunk's section path is its headings, or the title for
    the text before the first heading: the chat drops chunks with no path."""
    budget = max(MAX_TOKENS - count(item.title + " > ") - PATH_ALLOWANCE, MIN_BUDGET)
    chunks: list[Chunk] = []
    for section in parts:
        texts, current = [], ""
        for paragraph in section.paragraphs:
            for piece in pieces(paragraph, budget, count):
                joined = f"{current}\n\n{piece}" if current else piece
                if current and count(joined) > budget:
                    texts.append(current)
                    current = piece
                else:
                    current = joined
        texts.append(current)
        path = section.path or [item.title]
        prefix = " > ".join([item.title, *section.path])
        for text in texts:
            if len(re.findall(r"\w", text)) < MIN_WORD_CHARS:
                continue
            text_for_embedding = f"{prefix}\n{text}"
            ord_ = len(chunks)
            chunks.append(
                Chunk(
                    chunk_id=f"{item.item_id}#c{ord_:04d}",
                    item_id=item.item_id,
                    ord=ord_,
                    section_path=path,
                    text=text,
                    text_for_embedding=text_for_embedding,
                    n_tokens=count(text_for_embedding),
                    run_id=run_id,
                )
            )
    return chunks
