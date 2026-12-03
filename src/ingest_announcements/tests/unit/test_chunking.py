from datetime import UTC, datetime

import chunking
from extract import Section
from fake import count
from rumi_common.schemas import Item

ITEM = Item(item_id="lab:a-model", kind="announcement", source="lab", title="A model",
            text="Lead.", url="https://lab.example.test/a", published_at=datetime.now(UTC),
            ingested_at=datetime.now(UTC), run_id="r")  # fmt: skip


def test_paragraphs_join_up_to_the_budget_and_paths_are_never_empty(monkeypatch):
    monkeypatch.setattr(chunking, "MAX_TOKENS", 60)
    monkeypatch.setattr(chunking, "PATH_ALLOWANCE", 0)
    monkeypatch.setattr(chunking, "MIN_BUDGET", 10)
    words = "word " * 20
    parts = [Section([], [words, words]), Section(["Results"], [words, words, words])]
    chunks = chunking.chunk_post(ITEM, parts, count, "r")
    budget = 60 - count("A model > ")
    assert [c.section_path for c in chunks] == [["A model"], ["Results"], ["Results"]]
    assert all(count(c.text) <= budget for c in chunks)
    assert chunks[1].text_for_embedding.startswith("A model > Results\n")
    assert chunks[0].text_for_embedding.startswith("A model\n")  # the title once
    assert [c.chunk_id for c in chunks] == ["lab:a-model#c0000", "lab:a-model#c0001",
                                            "lab:a-model#c0002"]  # fmt: skip
    assert chunks[2].n_tokens == count(chunks[2].text_for_embedding)


def test_long_paragraphs_are_cut_between_sentences_then_words():
    sentence = "This sentence has exactly eight words in it."
    assert chunking.pieces(" ".join([sentence] * 3), 10, count) == [sentence] * 3
    assert chunking.pieces("a b c d e f g", 3, count) == ["a b c", "d e f", "g"]
    assert chunking.pieces("unbroken", 0, count) == ["unbroken"]


def test_tiny_pieces_are_dropped():
    chunks = chunking.chunk_post(ITEM, [Section(["Share"], ["Learn more"])], count, "r")
    assert chunks == []
