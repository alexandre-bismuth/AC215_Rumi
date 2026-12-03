"""Invite-only Gemini (invites.py and the gate in llm.py), on a real Postgres: requests, approval by
an admin, the credit, and every caller of Gemini, with Gemini's client replaced by a fake. Sign-in
is required, as on Cloud Run, with fake tokens: Ada is the admin, Grace and Alan are users.

Skipped unless TEST_DATABASE_URL is set, as test_chat.py.
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import invites
import llm
import psycopg
import pytest
import search
import sources
from fastapi.testclient import TestClient
from google.genai import types
from google.oauth2 import id_token
from main import app
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
PAPER = "arxiv:2506.05176"  # in the mock file
PEOPLE = {"ada": "uid-ada", "grace": "uid-grace", "alan": "uid-alan"}
client = TestClient(app)


def as_(name: str) -> dict:
    return {"Authorization": f"Bearer token-{name}"}


def connect() -> psycopg.Connection:
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options="-c search_path=invites_test,public")  # fmt: skip


class FakeModels:
    """Gemini's client.models: counts the calls, answers JSON every caller can read, and reports
    1M input and 100k output tokens per call ($2.25 with Hydrogen)."""

    def __init__(self):
        self.calls = 0
        self.delay = 0  # seconds each answer takes

    def answer(self):
        self.calls += 1
        time.sleep(self.delay)
        text = json.dumps({"questions": ["Why?"], "papers": [], "summary": "I work on retrieval.",
                           "topics": []})  # fmt: skip
        usage = types.GenerateContentResponseUsageMetadata(
            prompt_token_count=1_000_000, candidates_token_count=100_000, thoughts_token_count=0
        )
        return SimpleNamespace(text=text, usage_metadata=usage)

    def generate_content(self, model, contents, config):
        return self.answer()

    def generate_content_stream(self, model, contents, config):
        yield self.answer()


@pytest.fixture
def gemini(monkeypatch):
    """An empty test schema with the API's tables, sign-in required, and the fake Gemini."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL is not set")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS invites_test CASCADE")
        conn.execute("CREATE SCHEMA invites_test")
    monkeypatch.setattr(search, "connect", connect)
    with TestClient(app):  # the API's startup creates the tables
        pass

    monkeypatch.delenv("SIGN_IN", raising=False)
    monkeypatch.setenv("ADMIN_UIDS", "uid-ada")
    monkeypatch.delenv("GEMINI_CREDIT", raising=False)

    def verify(token, request, audience, clock_skew_in_seconds):
        name = token.removeprefix("token-")
        return {"iss": "https://securetoken.google.com/rumi-ac215", "sub": PEOPLE[name],
                "email": f"{name}@example.com", "firebase": {"sign_in_provider": "github.com"}}  # fmt: skip

    monkeypatch.setattr(id_token, "verify_firebase_token", verify)
    models = FakeModels()
    monkeypatch.setattr(llm, "_client", lambda: SimpleNamespace(models=models))
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-4-hydrogen")
    monkeypatch.setenv("CHAT_MODEL", "gemini-4-hydrogen")
    yield models
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA invites_test CASCADE")


def state(name: str) -> dict:
    return client.get("/gemini", headers=as_(name)).json()


def approve(name: str, decision: str = "approve"):
    return client.post(f"/admin/gemini/{PEOPLE[name]}", json={"decision": decision},
                       headers=as_("ada"))  # fmt: skip


def spend(name: str) -> list[dict]:
    """A person's spend rows, or the platform's (name "platform")."""
    with connect() as conn:
        return conn.execute("SELECT kind, model, input_tokens, output_tokens, thinking_tokens, "
                            "estimated, dollars::float FROM gemini_spend WHERE user_id = %s",
                            (PEOPLE.get(name, name),)).fetchall()  # fmt: skip


def test_a_request_waits_for_an_admin_then_brings_ten_dollars(gemini):
    assert state("grace") == {"state": "none", "credit": None, "left": None, "available": True,
                              "admin": False, "pending": None}  # fmt: skip
    assert client.post("/gemini/request", headers=as_("grace")).json()["state"] == "requested"
    assert client.post("/gemini/request", headers=as_("grace")).json()["state"] == "requested"
    assert state("ada")["pending"] == 1 and state("ada")["admin"] is True

    [waiting] = client.get("/admin/gemini", headers=as_("ada")).json()
    assert (waiting["email"], waiting["provider"], waiting["status"]) == (
        "grace@example.com", "github.com", "requested",
    )  # fmt: skip
    assert approve("grace").json()["status"] == "approved"
    assert state("grace") == {"state": "on", "credit": 10.0, "left": 10.0, "available": True,
                              "admin": False, "pending": None}  # fmt: skip
    assert state("ada")["pending"] == 0
    assert approve("grace").status_code == 409  # a second click grants nothing more


def test_a_declined_request_stays_declined_until_an_admin_approves_it(gemini):
    client.post("/gemini/request", headers=as_("grace"))
    assert approve("grace", "decline").json()["status"] == "declined"
    assert client.post("/gemini/request", headers=as_("grace")).json()["state"] == "declined"
    assert approve("grace", "decline").status_code == 409
    # A decline by mistake can be undone, once.
    assert approve("grace").json()["status"] == "approved"
    assert approve("grace").status_code == 409


def test_only_admins_list_and_decide(gemini):
    client.post("/gemini/request", headers=as_("grace"))
    assert client.get("/admin/gemini", headers=as_("grace")).status_code == 403
    response = client.post(f"/admin/gemini/{PEOPLE['grace']}", json={"decision": "approve"},
                           headers=as_("grace"))  # fmt: skip
    assert response.status_code == 403
    assert state("grace")["state"] == "requested"
    assert client.get("/admin/gemini").status_code == 401  # no sign-in


def test_no_admins_without_admin_uids(gemini, monkeypatch):
    monkeypatch.delenv("ADMIN_UIDS")
    assert client.get("/admin/gemini", headers=as_("ada")).status_code == 403


def test_without_access_no_feature_reaches_gemini_and_the_app_still_works(gemini):
    headers = as_("grace")
    chat_state = client.get(f"/chat/{PAPER}", headers=headers).json()
    assert chat_state["access"]["state"] == "none"
    response = client.post(f"/chat/{PAPER}", json={"mode": "paper", "text": "Why?"},
                           headers=headers)  # fmt: skip
    assert response.status_code == 403 and response.json()["detail"] == {"state": "none"}
    suggested = client.get(f"/chat/{PAPER}/suggestions?mode=paper", headers=headers).json()
    assert len(suggested) == 3  # the fixed questions
    client.put("/sources/description", json={"text": "I work on dense retrieval."},
               headers=headers)  # fmt: skip
    assert client.get("/topics/picks", headers=headers).status_code == 200  # keyword topics
    assert gemini.calls == 0 and spend("grace") == []
    with connect() as conn:  # the refused question was neither saved nor counted
        assert conn.execute("SELECT count(*) AS n FROM chat_calls").fetchone()["n"] == 0
        assert conn.execute("SELECT count(*) AS n FROM messages").fetchone()["n"] == 0


def test_every_feature_is_charged_to_the_user_who_asked(gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_CREDIT", "20")
    client.post("/gemini/request", headers=as_("grace"))
    approve("grace")
    headers = as_("grace")
    client.put("/sources/description", json={"text": "I work on dense retrieval."},
               headers=headers)  # fmt: skip
    client.post("/digest/texts", json={"ids": [PAPER]}, headers=headers)
    client.get(f"/chat/{PAPER}/suggestions?mode=paper", headers=headers)
    response = client.post(f"/chat/{PAPER}", json={"mode": "paper", "text": "Why?"},
                           headers=headers)  # fmt: skip
    assert response.status_code == 200
    # Source summary, suggestions, the answer and its follow-ups: one row each. The paper's
    # texts, which every reader shares, are the platform's row.
    rows = spend("grace")
    assert gemini.calls == 5 and [r["kind"] for r in rows] == ["suggest"] * 2 + ["chat", "suggest"]
    assert all(r["dollars"] == pytest.approx(2.25) and not r["estimated"] for r in rows)
    assert state("grace")["left"] == pytest.approx(20 - 4 * 2.25)
    assert [r["kind"] for r in spend("platform")] == ["suggest"] and spend("alan") == []
    # Counts and dollars only: no column could hold a prompt or an answer.
    with connect() as conn:
        columns = {r["column_name"] for r in conn.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'gemini_spend'"
        )}  # fmt: skip
    assert columns == {"spend_id", "user_id", "kind", "model", "input_tokens", "output_tokens",
                       "thinking_tokens", "estimated", "dollars", "spent_at"}  # fmt: skip


def test_once_the_credit_is_spent_the_features_turn_off(gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_CREDIT", "3")  # what approval grants
    client.post("/gemini/request", headers=as_("grace"))
    approve("grace")
    headers = as_("grace")
    response = client.post(f"/chat/{PAPER}", json={"mode": "paper", "text": "Why?"},
                           headers=headers)  # fmt: skip
    assert response.status_code == 200  # $2.25 for the answer, $0.75 left: the follow-ups run
    assert state("grace") == {"state": "used_up", "credit": 3.0, "left": 0.0, "available": True,
                              "admin": False, "pending": None}  # fmt: skip
    response = client.post(f"/chat/{PAPER}", json={"mode": "paper", "text": "And?"},
                           headers=headers)  # fmt: skip
    assert response.status_code == 403 and response.json()["detail"] == {"state": "used_up"}
    assert client.get(f"/chat/{PAPER}", headers=headers).json()["access"]["state"] == "used_up"
    assert gemini.calls == 2  # the answer and its follow-ups; nothing after


def test_a_papers_texts_are_asked_for_any_reader_and_charged_to_the_platform(gemini):
    # Grace never asked for Gemini: her page still has Gemini write the paper's texts, which
    # every reader shares, and she pays nothing.
    client.post("/digest/texts", json={"ids": [PAPER]}, headers=as_("grace"))
    assert gemini.calls == 1
    assert spend("grace") == [] and state("grace")["state"] == "none"
    assert [r["dollars"] for r in spend("platform")] == [pytest.approx(2.25)]


def test_the_platform_stops_at_its_limit_for_the_day_and_starts_again_the_next(gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_PLATFORM_DAILY", "2")
    assert invites.access(invites.PLATFORM).left == 2
    with connect() as conn:  # yesterday's spend doesn't count against today
        conn.execute("INSERT INTO gemini_spend (user_id, kind, model, input_tokens, output_tokens,"
                     " thinking_tokens, dollars, spent_at) VALUES ('platform', 'suggest', 'm', 0, 0,"
                     " 0, 50, now() - interval '1 day')")  # fmt: skip
    assert invites.access(invites.PLATFORM).state == "on"
    client.post("/digest/texts", json={"ids": [PAPER]}, headers=as_("grace"))  # $2.25: past $2
    assert invites.access(invites.PLATFORM).state == "used_up"
    assert not llm.available("suggest", invites.PLATFORM)  # so no page has texts pending
    client.post("/digest/texts", json={"ids": [PAPER]}, headers=as_("grace"))
    assert gemini.calls == 1  # nothing more is asked today


def test_locally_everyone_counts_as_approved(gemini, monkeypatch):
    monkeypatch.setenv("SIGN_IN", "optional")
    assert client.get("/gemini").json()["state"] == "on"  # the development user, no row
    assert state("grace")["left"] == 10.0  # a sign-in sent locally too
    monkeypatch.setenv("GEMINI_INVITES", "required")  # to try the invite flow on a laptop
    assert client.get("/gemini").json()["state"] == "none"


def test_the_local_user_has_the_same_credit(gemini, monkeypatch):
    monkeypatch.setenv("SIGN_IN", "optional")
    monkeypatch.setenv("GEMINI_CREDIT", "1")
    sources.refresh("dev-user")  # nothing shared: no call
    client.put("/sources/description", json={"text": "I work on retrieval."})
    assert client.get("/gemini").json()["state"] == "used_up"


def test_deleting_the_account_removes_the_request_and_spend(gemini):
    client.post("/gemini/request", headers=as_("grace"))
    approve("grace")
    client.get(f"/chat/{PAPER}/suggestions?mode=paper", headers=as_("grace"))
    assert client.delete("/me", headers=as_("grace")).status_code == 204
    assert spend("grace") == [] and state("grace")["state"] == "none"


def test_a_copy_without_a_gemini_key_says_so(gemini, monkeypatch):
    monkeypatch.delenv("SUGGEST_MODEL")
    assert state("grace")["available"] is False


def test_parallel_calls_cant_all_pass_on_the_same_credit(gemini, monkeypatch):
    monkeypatch.setenv("GEMINI_CREDIT", "3")
    client.post("/gemini/request", headers=as_("grace"))
    approve("grace")
    gemini.delay = 0.3  # all ten are asked while the first ones still run

    def call(_):
        try:  # each may cost up to 200k output tokens at $7.50 per 1M: it holds $1.50
            return llm.generate("suggest", "Why?", max_output_tokens=200_000, user_id="uid-grace")
        except llm.NotAllowed as refused:
            return refused.state

    with ThreadPoolExecutor(10) as pool:
        results = list(pool.map(call, range(10)))
    # $3 holds two calls' most; the eight others are refused before reaching Gemini.
    assert gemini.calls == 2 and results.count("used_up") == 8
    assert [r["dollars"] for r in spend("grace")] == [pytest.approx(2.25)] * 2  # then settled
