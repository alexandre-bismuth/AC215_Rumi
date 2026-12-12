"""What the chat's model reads (chat.py): the paper's numbered sections, the user's context, the
order of the prompt and the history. A fake connection stands in for Postgres."""

import chat
import pytest
import sources
from models import Item

PAPER = Item(
    id="arxiv:2610.00001", kind="paper", source="arxiv", url="https://arxiv.org/abs/2610.00001",
    section="relevant", category="cs.CL", title="A Paper",
    authors=["Ada Lovelace", "Alan Turing"], summary="", description="",
    abstract="We study things.", submitted_date="2026-10-09",
)  # fmt: skip


class FakeConn:
    """Answers each query with the rows of the first table named in it."""

    def __init__(self, **tables):
        self.tables = tables

    def execute(self, sql, params=None):
        name = next(name for name in self.tables if name in sql)
        self.rows = self.tables[name]
        return self

    def fetchall(self):
        return self.rows


def chunk(path, text):
    return {"section_path": path, "text": text}


def test_sections_are_numbered_in_order_without_the_title_block_or_the_abstract():
    conn = FakeConn(chunks=[
        chunk([], "A Paper. Ada Lovelace, Alan Turing"),
        chunk(["Abstract"], "We study things."),
        chunk(["1 Introduction"], "Intro text."),
        chunk(["2 Method", "2.1 Setup"], "Setup text."),
        chunk(["2 Method", "2.1 Setup"], "More setup."),
        chunk(["3 Results"], "Results text."),
    ])  # fmt: skip
    text, sections, full = chat.paper_text(conn, PAPER)
    assert full
    assert [(s.id, s.title) for s in sections] == [
        ("S1", "1 Introduction"), ("S2", "2.1 Setup"), ("S3", "3 Results"),
    ]  # fmt: skip
    assert "[S2] 2 Method > 2.1 Setup\nSetup text.\nMore setup." in text
    assert "Authors: Ada Lovelace, Alan Turing" in text
    assert text.count("We study things.") == 1  # the abstract, once


def test_a_paper_without_text_has_only_its_abstract():
    placeholder = chat.PLACEHOLDER + ", because its licence does not allow redistribution."
    for rows in ([], [chunk(["1 Introduction"], placeholder)]):
        text, sections, full = chat.paper_text(FakeConn(chunks=rows), PAPER)
        assert not full and sections == []
        assert "Only the abstract is available" in text


def test_a_long_paper_is_cut_at_a_chunk_and_says_so(monkeypatch):
    monkeypatch.setattr(chat, "PAPER_CHARS", 25)
    conn = FakeConn(chunks=[
        chunk(["1 Introduction"], "x" * 20),
        chunk(["Appendix A Proofs"], "y" * 20),
    ])  # fmt: skip
    text, sections, _ = chat.paper_text(conn, PAPER)
    assert [s.title for s in sections] == ["1 Introduction"]
    assert "y" * 20 not in text
    assert "left out for length, from Appendix A Proofs" in text


def test_research_mode_adds_sources_and_votes_and_names_them(monkeypatch):
    shared = [
        {"kind": "description", "title": "Description", "text": "My own words."},
        {"kind": "pdf", "title": "cv.pdf", "text": "I build recommenders."},
    ]
    monkeypatch.setattr(sources, "for_chat", lambda conn, user_id: shared)
    conn = FakeConn(
        feedback=[{"vote": "up", "title": "Liked"}, {"vote": "down", "title": "Disliked"}]
    )
    text, using = chat.about_user(conn, "u1", "research", "I study retrieval.")
    assert using == ["Your description", "cv.pdf", "Your votes"]
    assert "I study retrieval." in text and "I build recommenders." in text
    assert "My own words." not in text  # the description is in the profile text already
    assert "more like: Liked" in text and "less like: Disliked" in text
    # About this paper uses neither.
    text, using = chat.about_user(conn, "u1", "paper", "I study retrieval.")
    assert using == ["Your description"] and "cv.pdf" not in text


def test_sources_are_cut_in_all_at_the_cap(monkeypatch):
    monkeypatch.setattr(chat, "SOURCES_CHARS", 10)
    shared = [
        {"kind": "pdf", "title": "a", "text": "1234567"},
        {"kind": "github", "title": "b", "text": "89abcdef"},
        {"kind": "link", "title": "c", "text": "z"},
    ]
    monkeypatch.setattr(sources, "for_chat", lambda conn, user_id: shared)
    assert chat.user_sources(None, "u1") == [
        {"title": "a", "text": "1234567"}, {"title": "b", "text": "89a"},
    ]  # fmt: skip


def test_the_paper_comes_before_what_is_the_users_own():
    # The same beginning for every user of a paper, so Gemini can reuse it from its cache.
    prompt = chat.system_prompt(PAPER, "PAPER TEXT", "USER TEXT", "expert", "research")
    assert prompt.startswith(chat.RULES.format(noun="paper", short="abstract", what="arXiv paper"))
    assert (
        prompt.index("PAPER TEXT")
        < prompt.index("USER TEXT")
        < prompt.index(chat.MODES["research"].format(noun="paper"))
    )
    assert chat.LEVELS["expert"] in prompt


@pytest.mark.parametrize(
    ("rows", "roles"),
    [
        ([("user", "q1"), ("model", "a1"), ("user", "q2")], ["user", "model", "user"]),
        # A question left without an answer (an error) is replaced by the next one.
        ([("user", "q1"), ("user", "q2")], ["user"]),
        # Cut by the history's length in the middle of a turn: it starts with a question.
        ([("model", "a0"), ("user", "q1")], ["user"]),
    ],
)
def test_the_history_alternates_and_starts_with_a_question(rows, roles):
    # history() reads the latest first.
    conn = FakeConn(messages=[{"role": r, "text": t} for r, t in reversed(rows)])
    turns = chat.history(conn, 1)
    assert [t["role"] for t in turns] == roles
    assert turns[-1]["parts"] == [{"text": rows[-1][1]}]


NEWS = Item(
    id="openai:new-models", kind="announcement", source="openai", url="https://openai.com/index/x/",
    section="relevant", category="", title="New models", authors=[], summary="", description="",
    abstract="Two new models.", submitted_date="2024-01-25",
)  # fmt: skip


def test_an_arxiv_paper_is_named_as_before():
    text, _, _ = chat.paper_text(FakeConn(chunks=[]), PAPER)
    assert text.startswith(
        "Title: A Paper\nAuthors: Ada Lovelace, Alan Turing\n"
        "arXiv 2610.00001, cs.CL, submitted 2026-10-09\n\nAbstract: We study things."
    )
    prompt = chat.system_prompt(PAPER, text, "USER", "practitioner", "paper")
    assert prompt.startswith("You are Rumi, a research assistant. A researcher is reading the "
                             "arXiv paper below")  # fmt: skip
    assert "Don't cite the abstract." in prompt and "# The paper\n" in prompt


def test_an_announcement_is_never_called_an_arxiv_paper():
    text, sections, full = chat.paper_text(FakeConn(chunks=[]), NEWS)
    assert sections == [] and not full
    assert text == (
        "Title: New models\nOpenAI announcement, published 2024-01-25\n\n"
        "Excerpt: Two new models.\n\nOnly the excerpt is available: say so if a question needs more."
    )
    prompt = chat.system_prompt(NEWS, text, "USER", "practitioner", "research")
    assert "arXiv" not in prompt and "paper" not in prompt
    assert "reading the OpenAI announcement below" in prompt
    assert "# The announcement\n" in prompt and "specific to this announcement." in prompt


def test_braces_in_the_texts_are_kept():
    prompt = chat.system_prompt(NEWS, "f(x) = {a, b}", "My {set}", "expert", "paper")
    assert "f(x) = {a, b}" in prompt and "My {set}" in prompt
