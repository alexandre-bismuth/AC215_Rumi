"""Onboarding's routes and tables (onboarding.py, topics.py, sources.py) on a real Postgres.

Skipped unless TEST_DATABASE_URL is set, as in test_accounts.py. The tables live in their own
schema, dropped at the end. Connectors and Gemini are stubbed: no test goes on the internet.
"""

import os

import connectors
import llm
import onboarding
import psycopg
import pytest
import search
import sources
import topics
import users
from fastapi.testclient import TestClient
from main import app
from models import User
from psycopg.rows import dict_row
from tests.unit.test_connectors import make_pdf

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
SCHEMA = "onboarding_test"


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                           options=f"-c search_path={SCHEMA},public")  # fmt: skip


@pytest.fixture
def db(monkeypatch):
    """An empty test schema with the API's tables, and a connection to it. Gemini is off."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
        conn.execute(f"CREATE SCHEMA {SCHEMA}")
    monkeypatch.setattr(search, "connect", connect)
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: False)
    with TestClient(app):  # its startup creates the tables
        pass
    with connect() as conn:
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(f"DROP SCHEMA {SCHEMA} CASCADE")


@pytest.fixture
def client(db):
    return TestClient(app)


def as_user(user_id: str):
    """Requests from another signed-in user than the development one."""
    app.dependency_overrides[users.get_current_user] = lambda: User(
        id=user_id, email=f"{user_id}@example.com"
    )


@pytest.fixture(autouse=True)
def signed_in_as_dev():
    yield
    app.dependency_overrides.clear()


def interests(db, user_id=users.DEV_USER.id):
    row = db.execute("SELECT interests FROM profiles WHERE user_id = %s", (user_id,)).fetchone()
    return row and row["interests"]


@pytest.fixture
def github(monkeypatch):
    """GitHub answers with one repository about retrieval."""
    read = connectors.Read("github.com/ada", "1 repository", "rumi. Dense retrieval and RAG.",
                           "https://github.com/ada")  # fmt: skip
    monkeypatch.setattr(connectors, "github", lambda value: read)


# --- Tables and catalog ---


def test_the_catalog_is_loaded_and_loading_it_again_keeps_follows(db, client):
    assert client.put("/topics/followed/cs.CL").status_code == 200
    onboarding.create_tables()  # as on the next start
    n = db.execute("SELECT count(*) AS n FROM topics").fetchone()["n"]
    assert n == len(topics.CATALOG)
    assert [t["id"] for t in client.get("/topics/followed").json()] == ["cs.CL"]


def test_the_whole_catalog_lists_what_the_user_follows(client):
    client.put("/topics/followed/anthropic")
    listed = client.get("/topics").json()
    assert len(listed) == len(topics.CATALOG)
    assert listed[0] == {"id": "reasoning-models", "name": "Reasoning models", "kind": "area",
                         "followed": False}  # fmt: skip
    assert [t["id"] for t in listed if t["followed"]] == ["anthropic"]


def test_search_finds_topics_by_name_alias_and_code(client):
    names = [t["name"] for t in client.get("/topics/search", params={"q": "quantum"}).json()]
    assert names[:3] == ["Quantum computing", "Quantum machine learning", "Quantum mechanics"]
    assert "Quantum physics" in names  # quant-ph, after the areas
    assert client.get("/topics/search", params={"q": "RAG"}).json()[0]["id"] == (
        "retrieval-augmented-generation"
    )
    assert client.get("/topics/search", params={"q": "cs.cl"}).json()[0]["id"] == "cs.CL"
    assert client.get("/topics/search", params={"q": "100%_"}).json() == []  # no wildcards
    assert client.get("/topics/search", params={"q": ""}).status_code == 422


# --- The profile text ---


def test_description_topics_and_sources_make_the_profile_text(db, client, github, monkeypatch):
    assert client.put("/sources/description", json={"text": "  I recommend papers.  "}).json()[
        "description"] == "I recommend papers."  # fmt: skip
    assert interests(db) is None  # no profile before step 2's "Build my front page"

    client.put("/topics/followed", json={"ids": ["retrieval-and-embeddings", "anthropic"]})
    assert interests(db) == (
        "I recommend papers.\n\nTopics I follow: Retrieval and embeddings, Anthropic."
    )

    # With Gemini, adding a source adds its summary at the end.
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    monkeypatch.setattr(
        sources, "ask_gemini", lambda shared, user_id: ("I work on retrieval.", ["cs.IR"])
    )
    source = client.post("/sources/github", json={"value": "ada"}).json()
    assert source["title"] == "github.com/ada" and source["kind"] == "github"
    assert interests(db).endswith("Anthropic.\n\nI work on retrieval.")
    assert len(interests(db)) < 2000

    # Removing the source removes its summary from the text.
    listed = client.delete(f"/sources/{source['id']}").json()
    assert listed["sources"] == []
    assert interests(db) == (
        "I recommend papers.\n\nTopics I follow: Retrieval and embeddings, Anthropic."
    )


def test_the_profile_exists_only_once_onboarding_is_done(db, client, github):
    # GET /profile's 404 is what sends a user to /welcome (app/page.js).
    client.post("/sources/github", json={"value": "ada"})
    client.put("/sources/description", json={"text": "Retrieval."})
    client.put("/topics/followed/cs.IR")  # from /topics, before finishing onboarding
    assert client.get("/profile").status_code == 404
    client.put("/topics/followed", json={"ids": ["cs.IR"]})  # "Build my front page"
    assert client.get("/profile").json()["interests"].startswith("Retrieval.")


def test_a_new_text_clears_the_stored_vector(db, client):
    client.put("/topics/followed", json={"ids": ["cs.IR"]})
    client.put("/sources/description", json={"text": "Retrieval."})
    db.execute("UPDATE profiles SET embedding = array_fill(0.1, ARRAY[1024])::vector, "
               "embedding_model = 'm'")  # fmt: skip
    client.put("/sources/description", json={"text": "Retrieval."})  # the same text
    assert db.execute("SELECT embedding_model FROM profiles").fetchone()["embedding_model"] == "m"
    client.put("/sources/description", json={"text": "Ranking."})
    assert db.execute("SELECT embedding_model FROM profiles").fetchone()["embedding_model"] is None


def test_removing_everything_removes_the_profile(db, client):
    client.put("/topics/followed", json={"ids": ["cs.CL"]})
    assert interests(db) == "Topics I follow: Computation and language."
    client.delete("/topics/followed/cs.CL")
    assert interests(db) is None  # the app sends them to onboarding again


def test_old_profiles_become_descriptions_when_the_sources_table_is_made(db, client):
    db.execute("DROP TABLE sources")  # as before this onboarding
    db.execute("INSERT INTO users (user_id, email) VALUES ('dev-user', 'dev@rumi.local')")
    db.execute("INSERT INTO profiles (user_id, interests) VALUES ('dev-user', 'I study parsing.')")
    onboarding.create_tables()
    onboarding.create_tables()  # only once
    assert client.get("/sources").json()["description"] == "I study parsing."
    client.put("/topics/followed/cs.CL")
    assert interests(db) == "I study parsing.\n\nTopics I follow: Computation and language."
    assert client.get("/sources").json()["description"] == "I study parsing."


def test_the_description_has_a_length_limit(client):
    assert client.put("/sources/description", json={"text": "x" * 1001}).status_code == 422


# --- Sources ---


def test_a_pdf_upload_keeps_its_text_not_the_file(db, client):
    response = client.post(
        "/sources/file?kind=linkedin",
        content=make_pdf("Machine translation"),
        headers={"x-file-name": "Profile%20(1).pdf"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Profile (1).pdf"
    row = db.execute("SELECT kind, detail, text FROM sources").fetchone()
    assert row == {"kind": "linkedin", "detail": "1 page", "text": "Machine translation"}


def test_bad_uploads_say_why(client, monkeypatch):
    assert client.post("/sources/file", content=b"not a pdf").status_code == 422
    monkeypatch.setattr(connectors, "MAX_PDF_BYTES", 100)
    response = client.post("/sources/file", content=make_pdf("too long"))
    assert response.status_code == 413
    assert client.post("/sources/file?kind=exe", content=make_pdf("x")).status_code == 422


def test_connector_errors_come_back_as_422_with_their_message(client, monkeypatch):
    def refuse(value):
        raise connectors.SourceError("Rumi only opens public web pages.")

    monkeypatch.setattr(connectors, "link", refuse)
    response = client.post("/sources/link", json={"value": "http://10.0.0.1"})
    assert response.status_code == 422
    assert response.json()["detail"] == "Rumi only opens public web pages."


def test_notes_are_one_source(client):
    response = client.post(
        "/sources/notes", json={"title": "Vault", "text": "# A\nRAG", "notes": 2}
    )
    assert response.json()["detail"] == "2 notes"


def test_a_user_has_at_most_max_sources(client, github, monkeypatch):
    monkeypatch.setattr(sources, "MAX_SOURCES", 1)
    assert client.post("/sources/github", json={"value": "ada"}).status_code == 200
    response = client.post("/sources/github", json={"value": "ada"})
    assert response.status_code == 409 and "remove one first" in response.json()["detail"]


def test_users_only_see_and_remove_their_own_sources(client, github):
    source = client.post("/sources/github", json={"value": "ada"}).json()
    as_user("someone-else")
    assert client.get("/sources").json()["sources"] == []
    assert client.delete(f"/sources/{source['id']}").status_code == 404


# --- Step 2's sections ---


def test_picks_show_suggestions_first_and_no_topic_twice(client, github):
    client.put("/sources/description", json={"text": "I build RAG with dense retrieval at NVIDIA."})
    picks = client.get("/topics/picks").json()
    assert picks["from_work"][:2] == [
        {"id": "retrieval-augmented-generation", "name": "Retrieval-augmented generation",
         "kind": "area"},
        {"id": "retrieval-and-embeddings", "name": "Retrieval and embeddings", "kind": "area"},
    ]  # fmt: skip
    assert picks["labs"][0]["id"] == "nvidia"
    assert picks["based_on"] == ["your description"]
    sections = ["from_work", "hottest", "labs", "nearby", "others"]
    shown = [t["id"] for name in sections for t in picks[name]]
    assert len(shown) == len(set(shown))
    assert picks["nearby"]  # related to the suggestions
    # Nothing followed yet: the top three suggestions are selected; a lab only when Gemini
    # suggested it, not a keyword (this one).
    assert picks["selected"] == [t["id"] for t in picks["from_work"][:3]]
    assert "count" not in str(picks) and "followers" not in str(picks)


def test_hottest_counts_a_topic_only_once_enough_users_follow_it(db, client):
    def hottest():
        return [t["id"] for t in client.get("/topics/picks").json()["hottest"]]

    assert hottest()[0] == "reasoning-models"  # the catalog's order, with no users
    for i in range(topics.MIN_FOLLOWERS - 1):
        as_user(f"u{i}")
        client.put("/topics/followed/quant-ph")
    as_user("viewer")
    assert "quant-ph" not in hottest()  # two people's choice isn't shown to everyone
    as_user("u-last")
    client.put("/topics/followed/quant-ph")
    as_user("viewer")
    assert hottest()[0] == "quant-ph"


def test_followed_topics_are_selected_and_shown_somewhere(client):
    client.put("/topics/followed", json={"ids": ["cs.CL", "physics.optics"]})
    picks = client.get("/topics/picks").json()
    assert picks["selected"] == ["cs.CL", "physics.optics"]
    assert {"cs.CL", "physics.optics"} <= {t["id"] for t in picks["others"]}


def test_suggested_labs_are_selected_when_gemini_suggested_them(client, monkeypatch):
    monkeypatch.setenv("SUGGEST_MODEL", "gemini-test")
    monkeypatch.setattr(llm, "available", lambda use, user_id=None: True)
    monkeypatch.setattr(sources, "ask_gemini", lambda shared, user_id: ("", ["cs.IR", "anthropic"]))
    client.put("/sources/description", json={"text": "Retrieval at Anthropic."})
    assert client.get("/topics/picks").json()["selected"] == ["cs.IR", "anthropic"]


def test_search_needs_a_sign_in_where_it_is_required(client, monkeypatch):
    monkeypatch.setenv("SIGN_IN", "required")
    assert client.get("/topics/search", params={"q": "rag"}).status_code == 401


def test_unknown_topics_are_refused(client):
    assert client.put("/topics/followed/nope").status_code == 422
    assert client.put("/topics/followed", json={"ids": ["cs.CL", "nope"]}).status_code == 422
    assert client.get("/topics/followed").json() == []


# --- Deleting a user ---


def test_delete_user_removes_everything_in_the_callers_transaction(db, client, github):
    client.put("/sources/description", json={"text": "Retrieval."})
    client.post("/sources/github", json={"value": "ada"})
    client.put("/topics/followed/cs.CL")
    tables = ["sources", "source_summaries", "user_topics"]

    def counts():
        return [db.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"] for t in tables]

    assert counts() == [2, 1, 1]
    with pytest.raises(RuntimeError), db.transaction():
        onboarding.delete_user(db, users.DEV_USER.id)
        raise RuntimeError("another lane's delete failed")
    assert counts() == [2, 1, 1]  # rolled back with the rest of DELETE /me
    with db.transaction():
        onboarding.delete_user(db, users.DEV_USER.id)
    assert counts() == [0, 0, 0]
