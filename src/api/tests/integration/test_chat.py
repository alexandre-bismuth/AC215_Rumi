"""The paper chat's routes (chat.py) and related papers (paper.py), on a real Postgres, with Gemini
replaced by a fake that answers in fixed pieces.

Skipped unless TEST_DATABASE_URL is set, as in test_accounts.py. The tables are created by the
API's startup in their own schema, dropped at the end. Papers come from the mock file (mock mode).
"""

import asyncio
import contextlib
import json
import os

import chat
import httpx
import llm
import psycopg
import pytest
import search
from fastapi.testclient import TestClient
from main import app
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
COUNTS = {"model": "gemini-chat", "input": 900, "cached": 600, "output": 40, "thinking": 25,
          "seconds": 1.5}  # fmt: skip
PAPER = "arxiv:2506.05176"  # Qwen3 Embedding, in the mock file
client = TestClient(app)


def connect() -> psycopg.Connection:
    options = "-c search_path=chat_test,public"
    return psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=options
    )


@pytest.fixture
def db(monkeypatch):
    """A connection to an empty test schema, with the API's tables."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS chat_test CASCADE")
        conn.execute("CREATE SCHEMA chat_test")
    monkeypatch.setattr(search, "connect", connect)
    with TestClient(app):  # "with" runs the API's startup
        pass
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA chat_test CASCADE")


class FakeGemini:
    """llm.stream and llm.generate: records what they were sent, answers in fixed pieces."""

    def __init__(self):
        self.pieces = ["Qwen3 Embedding ", "trains on synthetic pairs [S1]."]
        self.fail_after = None  # raise after this many pieces
        self.streams, self.generated = [], []

    def stream(self, use, contents, *, system=None, max_output_tokens=None, usage=None, user_id):
        self.streams.append({"use": use, "contents": contents, "system": system,
                             "max_output_tokens": max_output_tokens, "user": user_id})  # fmt: skip
        try:
            for i, piece in enumerate(self.pieces):
                if i == self.fail_after:
                    raise httpx.ReadTimeout("Gemini stopped answering")
                yield piece
        finally:  # as llm.py: the counts, however the stream ends
            usage.update(COUNTS)

    def generate(self, use, contents, *, usage=None, user_id, **options):
        assert user_id == "dev-user"  # every call is charged to the user who asked
        self.generated.append(contents)
        usage.update(COUNTS, model="gemini-suggest")
        return json.dumps(
            {"questions": ["Why synthetic data?", "How big is it?", "Which baseline?"]}
        )


@pytest.fixture
def gemini(monkeypatch):
    fake = FakeGemini()
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    monkeypatch.setattr(llm, "stream", fake.stream)
    monkeypatch.setattr(llm, "generate", fake.generate)
    return fake


def ask(text="What is new here?", mode="paper", **body):
    response = client.post(f"/chat/{PAPER}", json={"mode": mode, "text": text, **body})
    events = (
        [json.loads(line) for line in response.text.splitlines()] if response.is_success else []
    )
    return response, events


def add_chunks(db, rows, since=None):
    """A minimal chunks table in the test schema, holding the given (section_path, text) rows of
    a paper of 2026-10-09, and index's view of the oldest edition that keeps its chunks."""
    db.execute("CREATE TABLE chunks (item_id text, ord int, section_path text[], text text)")
    db.execute("CREATE TABLE items (item_id text, day date, title text)")
    db.execute("INSERT INTO items VALUES (%s, '2026-10-09', 'Qwen3 Embedding')", (PAPER,))
    day = f"'{since}'" if since else "NULL"  # a view takes no query parameters
    db.execute(f"CREATE VIEW passages_since AS SELECT {day}::date AS day")
    for ord, (path, text) in enumerate(rows):
        db.execute("INSERT INTO chunks VALUES (%s, %s, %s, %s)", (PAPER, ord, path, text))


def test_without_a_gemini_key_the_chat_says_it_is_unavailable(db, monkeypatch):
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: False)
    assert client.get(f"/chat/{PAPER}").json()["available"] is False
    response, _ = ask()
    assert response.status_code == 503
    assert response.json()["detail"] == chat.UNAVAILABLE


def test_an_answer_streams_then_both_messages_are_shown_again(db, gemini):
    response, events = ask()
    assert response.headers["content-type"] == "application/x-ndjson"
    assert [e["type"] for e in events] == ["start", "delta", "delta", "done", "followups"]
    assert events[0]["remaining"] == chat.DAILY_LIMIT - 1
    assert gemini.streams[0]["user"] == "dev-user"  # charged to the user who asked
    assert events[-1]["questions"] == ["Why synthetic data?", "How big is it?", "Which baseline?"]

    state = client.get(f"/chat/{PAPER}").json()
    assert [(m["role"], m["text"], m["status"]) for m in state["paper"]["messages"]] == [
        ("user", "What is new here?", "done"),
        ("model", "Qwen3 Embedding trains on synthetic pairs [S1].", "done"),
    ]
    assert events[3]["id"] == state["paper"]["messages"][1]["id"]
    assert state["research"]["messages"] == []  # each mode has its own conversation
    assert state["used"] == 1
    # One answer and one set of follow-ups: their counts, never their text.
    calls = db.execute(
        "SELECT kind, model, input_tokens, cached_tokens, output_tokens, thinking_tokens, seconds "
        "FROM chat_calls ORDER BY call_id"
    ).fetchall()
    assert calls == [
        {"kind": "answer", "model": "gemini-chat", "input_tokens": 900, "cached_tokens": 600,
         "output_tokens": 40, "thinking_tokens": 25, "seconds": 1.5},
        {"kind": "suggest", "model": "gemini-suggest", "input_tokens": 900, "cached_tokens": 600,
         "output_tokens": 40, "thinking_tokens": 25, "seconds": 1.5},
    ]  # fmt: skip
    assert gemini.streams[0]["max_output_tokens"] == chat.ANSWER_TOKENS


def test_the_model_reads_the_paper_the_profile_the_level_and_the_history(db, gemini):
    client.post("/profile", json={"interests": "I build search engines for papers."})
    client.put("/chat/level", json={"level": "expert"})
    ask("First question")
    ask("Second question")
    sent = gemini.streams[-1]
    assert sent["use"] == "chat"
    assert "Title: Qwen3 Embedding" in sent["system"]
    assert "Only the abstract is available" in sent["system"]  # no chunks for this paper
    assert "I build search engines for papers." in sent["system"]
    assert chat.LEVELS["expert"] in sent["system"]
    assert [(t["role"], t["parts"][0]["text"][:15]) for t in sent["contents"]] == [
        ("user", "First question"), ("model", "Qwen3 Embedding"), ("user", "Second question"),
    ]  # fmt: skip
    state = client.get(f"/chat/{PAPER}").json()
    assert state["level"] == "expert"
    assert state["paper"]["using"] == ["This paper, abstract only", "Your description"]


def test_the_full_text_is_read_with_numbered_sections(db, gemini):
    add_chunks(db, [(["1 Introduction"], "We train embeddings."), (["2 Data"], "Synthetic pairs.")])
    state = client.get(f"/chat/{PAPER}").json()
    assert state["sections"] == [
        {"id": "S1", "title": "1 Introduction"},
        {"id": "S2", "title": "2 Data"},
    ]
    assert state["paper"]["using"][0] == "This paper, full text"
    ask()
    assert "[S2] 2 Data\nSynthetic pairs." in gemini.streams[0]["system"]


def test_a_chat_request_holds_one_connection_at_a_time(db, gemini, monkeypatch):
    # The pool has 4 connections. A request that takes a second one while holding the first could
    # stall: 4 paper pages opened at once each hold one and wait for another (audit 12/09, row 1).
    held, most = 0, 0

    @contextlib.contextmanager
    def counted():
        nonlocal held, most
        held += 1
        most = max(most, held)
        try:
            with connect() as conn:
                yield conn
        finally:
            held -= 1

    monkeypatch.setattr(search, "connect", counted)
    db.execute("INSERT INTO users (user_id, email) VALUES ('dev-user', 'dev@rumi.local')")
    db.execute("INSERT INTO sources (user_id, kind, title, text) VALUES "
               "('dev-user', 'pdf', 'cv-2026.pdf', 'I work on rerankers.')")  # fmt: skip
    assert client.get(f"/chat/{PAPER}").is_success
    client.get(f"/chat/{PAPER}/suggestions", params={"mode": "research"})
    ask(mode="research")
    assert gemini.streams and most == 1


def test_research_mode_reads_the_users_sources(db, gemini):
    # Lane A's table (sources.py), made at startup; its rows point to users.
    db.execute("INSERT INTO users (user_id, email) VALUES ('dev-user', 'dev@rumi.local'), "
               "('someone-else', 'else@example.com')")  # fmt: skip
    db.execute(
        "INSERT INTO sources (user_id, kind, title, text) VALUES "
        "('dev-user', 'pdf', 'cv-2026.pdf', 'I work on rerankers.'), "
        "('dev-user', 'description', 'Description', 'Already in the profile text.'), "
        "('someone-else', 'pdf', 'theirs.pdf', 'Private.')"
    )
    assert client.get(f"/chat/{PAPER}").json()["research"]["using"] == [
        "This paper, abstract only", "cv-2026.pdf",
    ]  # fmt: skip
    ask(mode="research")
    system = gemini.streams[0]["system"]
    assert "I work on rerankers." in system and "Private." not in system
    assert "Already in the profile text." not in system
    # Suggested questions read only the sources' titles: they must stay cheap.
    client.get(f"/chat/{PAPER}/suggestions", params={"mode": "research"})
    assert "cv-2026.pdf" in gemini.generated[-1]
    assert "I work on rerankers." not in gemini.generated[-1]
    assert chat.MODES["research"].format(noun="paper") in system


def test_the_daily_limit_holds_even_after_starting_over(db, gemini, monkeypatch):
    monkeypatch.setattr(chat, "DAILY_LIMIT", 2)
    assert ask()[0].status_code == 200
    assert client.delete(f"/chat/{PAPER}/paper").json() == {"deleted": True}
    assert client.get(f"/chat/{PAPER}").json()["paper"]["messages"] == []
    assert ask()[1][0] == {"type": "start", "remaining": 0}
    response, _ = ask()
    assert response.status_code == 429
    assert len(gemini.streams) == 2


def test_the_limit_counts_the_last_24_hours_whatever_the_time_zone(db, gemini):
    ask()
    db.execute("UPDATE chat_calls SET called_at = now() - interval '23 hours'")
    # A time zone that has just passed midnight doesn't reset the count.
    client.post("/profile", json={"interests": "retrieval", "timezone": "Pacific/Kiritimati"})
    assert client.get(f"/chat/{PAPER}").json()["used"] == 1
    db.execute("UPDATE chat_calls SET called_at = now() - interval '25 hours'")
    assert client.get(f"/chat/{PAPER}").json()["used"] == 0


def test_retry_replaces_the_last_answer(db, gemini):
    ask("Explain the loss")
    gemini.pieces = ["A better answer."]
    _, events = ask("", retry=True)
    assert events[-2]["type"] == "done"
    messages = client.get(f"/chat/{PAPER}").json()["paper"]["messages"]
    assert [(m["role"], m["text"]) for m in messages] == [
        ("user", "Explain the loss"), ("model", "A better answer."),
    ]  # fmt: skip
    # The question isn't sent twice.
    assert [t["role"] for t in gemini.streams[-1]["contents"]] == ["user"]


def test_retry_without_a_question_is_refused(db, gemini):
    assert ask("", retry=True)[0].status_code == 409
    assert ask("   ")[0].status_code == 422


def test_an_error_partway_keeps_what_was_written(db, gemini):
    gemini.fail_after = 1
    _, events = ask()
    assert [e["type"] for e in events] == ["start", "delta", "error"]
    model = client.get(f"/chat/{PAPER}").json()["paper"]["messages"][-1]
    assert (model["text"], model["status"]) == ("Qwen3 Embedding ", "failed")


def test_a_database_error_as_the_answer_starts_ends_it_with_an_error(db, gemini, monkeypatch):
    def unreachable(*args, **kwargs):  # the credit couldn't be checked: the pool stalled
        raise psycopg.OperationalError("couldn't get a connection")

    monkeypatch.setattr(llm, "stream", unreachable)
    _, events = ask()
    assert [e["type"] for e in events] == ["start", "error"]


def test_stop_keeps_what_was_written(db, gemini):
    # What Starlette does when the browser closes the connection: the events stop being read.
    item = chat.find_paper(PAPER, chat.User(id="dev-user", email="dev@rumi.local"))
    conversation = chat.conversation_id(db, "dev-user", PAPER, "paper")
    db.execute("INSERT INTO messages (conversation_id, role, text) VALUES (%s, 'user', 'Q')",
               (conversation,))  # fmt: skip
    call = db.execute("INSERT INTO chat_calls (user_id, kind, model) VALUES ('dev-user', "
                      "'answer', 'm') RETURNING call_id").fetchone()["call_id"]  # fmt: skip

    async def read_two_events_then_stop():
        events = chat.answer_events("dev-user", item, conversation, call, "system", [], "Q", 5)
        assert [json.loads(await anext(events))["type"] for _ in range(2)] == ["start", "delta"]
        await events.aclose()

    asyncio.run(read_two_events_then_stop())
    row = db.execute("SELECT text, status FROM messages WHERE role = 'model'").fetchone()
    assert row == {"text": "Qwen3 Embedding ", "status": "stopped"}
    # Its counts, when Gemini sent them before the stop; on Vertex it sends them only at the end,
    # and unknown counts are NULL, not 0.
    tokens = db.execute("SELECT input_tokens FROM chat_calls WHERE call_id = %s", (call,))
    assert tokens.fetchone() == {"input_tokens": 900}
    db.execute("UPDATE chat_calls SET input_tokens = NULL")
    unknown = {**COUNTS, "input": None, "cached": None, "output": None, "thinking": None}
    chat.save_answer(conversation, call, "", "stopped", unknown, 1.0)  # as llm.py gives them
    tokens = db.execute("SELECT input_tokens, seconds FROM chat_calls WHERE call_id = %s", (call,))
    assert tokens.fetchone() == {"input_tokens": None, "seconds": 1.5}


def test_suggestions_are_written_once_then_kept(db, gemini):
    first = client.get(f"/chat/{PAPER}/suggestions", params={"mode": "paper"}).json()
    again = client.get(f"/chat/{PAPER}/suggestions", params={"mode": "paper"}).json()
    assert first == again == ["Why synthetic data?", "How big is it?", "Which baseline?"]
    assert len(gemini.generated) == 1
    assert "Qwen3 Embedding" in gemini.generated[0]


def test_failed_suggestions_fall_back_and_are_not_kept(db, gemini, monkeypatch):
    monkeypatch.setattr(llm, "generate", lambda *args, **kwargs: "not json")
    suggested = client.get(f"/chat/{PAPER}/suggestions", params={"mode": "research"}).json()
    assert suggested == chat.FALLBACK["research"]
    saved = db.execute("SELECT suggestions FROM conversations").fetchone()["suggestions"]
    assert saved is None


def test_an_unknown_paper_is_404(db, gemini):
    assert client.get("/chat/arxiv:0000.00000").status_code == 404
    response = client.post("/chat/arxiv:0000.00000", json={"mode": "paper", "text": "Hi"})
    assert response.status_code == 404


def test_delete_user_removes_the_users_chats_and_only_theirs(db, gemini):
    ask()
    client.put("/chat/level", json={"level": "newcomer"})
    db.execute("INSERT INTO conversations (user_id, item_id, mode) VALUES ('other', %s, 'paper')",
               (PAPER,))  # fmt: skip
    with db.transaction():
        chat.delete_user(db, "dev-user")
    for table in ("messages", "chat_calls", "chat_settings"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()["count"] == 0
    assert db.execute("SELECT user_id FROM conversations").fetchall() == [{"user_id": "other"}]


def test_related_papers_are_the_closest_of_the_same_day(db):
    # Item vectors as index stores them: one per item and model, kept when the chunks are deleted.
    db.execute("CREATE TABLE items (item_id text, day date, title text)")
    db.execute("CREATE TABLE item_vectors (item_id text, model text, day date, "
               "embedding halfvec(2))")  # fmt: skip
    papers = [
        ("a", "2026-10-09", "This paper", [1, 0.1], search.EMBED_MODEL),
        ("b", "2026-10-09", "Close", [1, 0.1], search.EMBED_MODEL),
        ("c", "2026-10-09", "Far", [0, 1], search.EMBED_MODEL),
        ("d", "2026-10-08", "Another day", [1, 0.1], search.EMBED_MODEL),
        ("e", "2026-10-09", "Another model", [1, 0.1], "an older model"),
    ]
    for item_id, day, title, vector, model in papers:
        db.execute("INSERT INTO items VALUES (%s, %s, %s)", (item_id, day, title))
        db.execute("INSERT INTO item_vectors VALUES (%s, %s, %s, %s)",
                   (item_id, model, day, str(vector)))  # fmt: skip
    assert client.get("/items/a/related").json() == [{"id": "b", "title": "Close"}]
    assert client.get("/items/unknown/related").json() == []


def test_related_papers_without_an_index_are_none(db):
    assert client.get(f"/items/{PAPER}/related").json() == []


NEWS = "openai:new-embedding-models-and-api-updates"  # the example announcement of mock mode


def test_an_announcement_can_be_asked_about(db, gemini):
    state = client.get(f"/chat/{NEWS}").json()
    assert state["paper"]["using"][0] == "This announcement, excerpt only"
    response = client.post(f"/chat/{NEWS}", json={"mode": "paper", "text": "What is new?"})
    assert response.status_code == 200 and '"type": "done"' in response.text
    system = gemini.streams[0]["system"]
    assert "reading the OpenAI announcement below" in system and "arXiv" not in system
    client.get(f"/chat/{NEWS}/suggestions", params={"mode": "paper"})
    # The follow-ups' prompt, then the suggestions'.
    assert [p.split(":")[0] for p in gemini.generated] == ["Announcement", "Announcement"]
    assert not any("arXiv" in p for p in gemini.generated)


def test_an_announcements_fallback_questions_name_it(db, gemini, monkeypatch):
    def down(*args, **kwargs):
        raise llm.Unavailable("no key")

    monkeypatch.setattr(llm, "generate", down)
    questions = client.get(f"/chat/{NEWS}/suggestions", params={"mode": "paper"}).json()
    assert questions[0] == "What problem does this announcement solve?"


def test_a_paper_whose_passages_are_gone_is_read_from_its_abstract(db, gemini):
    # Older than the editions that keep their chunks: only its vote passage is left, for votes.
    add_chunks(db, [(["1 Introduction"], "We train embeddings.")], since="2026-11-30")
    state = client.get(f"/chat/{PAPER}").json()
    assert state["sections"] == [] and state["paper"]["using"][0] == "This paper, abstract only"
