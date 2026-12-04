"""Tests for the home's tables and SQL (home.py) on a real Postgres with pgvector: texts, saved
papers, topics compared with a day's papers, and paper search.

Skipped unless TEST_DATABASE_URL is set (test_search_sql.py's docstring shows how to start a
database). Everything is created in its own schema, dropped at the end.
"""

import contextlib
import json
import os
import uuid
from concurrent.futures import ThreadPoolExecutor

import home
import llm
import psycopg
import pytest
import search
from fastapi.testclient import TestClient
from main import app
from models import Item, User
from psycopg.rows import dict_row

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")
ADA = User(id="uid-ada", email="ada@example.com")

# The tables home.py reads that others create: index's items and chunks (3-dimensional vectors),
# and lane A's topics. The accounts and home tables come from the API's startup.
SCHEMA = """
CREATE TABLE items (
    item_id      text PRIMARY KEY,
    day          date NOT NULL,
    title        text NOT NULL,
    abstract     text NOT NULL,
    published_at timestamptz NOT NULL,
    categories   text[] NOT NULL,
    details      jsonb,
    kind         text NOT NULL DEFAULT 'paper',
    source       text NOT NULL DEFAULT 'arxiv',
    url          text NOT NULL DEFAULT 'https://arxiv.org/abs/2610.00001',
    run_id       text NOT NULL DEFAULT 'index-1'
);
CREATE TABLE chunks (
    chunk_id  text PRIMARY KEY,
    item_id   text NOT NULL REFERENCES items ON DELETE CASCADE,
    ord       int NOT NULL,
    text      text NOT NULL,
    embedding vector(3) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED,
    section_path text[] NOT NULL DEFAULT '{}'  -- for the item page's closest passage
);
"""
# Lane A's tables, with the columns home.py reads: replacing the real ones, if the API's startup
# made them, so these tests don't depend on lane A's catalog.
NO_TOPICS = "DROP TABLE IF EXISTS home_test.user_topics, home_test.topics CASCADE"
TOPICS = (
    NO_TOPICS
    + """;
CREATE TABLE topics (topic_id text PRIMARY KEY, name text NOT NULL, kind text NOT NULL,
                     aliases text[] NOT NULL);
CREATE TABLE user_topics (user_id text, topic_id text REFERENCES topics);
INSERT INTO topics VALUES ('speech', 'Speech recognition', 'area', '{ASR}'),
                          ('agents', 'LLM agents', 'area', '{}'),
                          ('cs.RO', 'Robotics', 'category', '{}'),
                          ('deepmind', 'Google DeepMind', 'lab', '{DeepMind}');
"""
)
# Papers of two days, each with the vector of its chunk: arxiv:1 is on speech ([1, 0, 0]), arxiv:2
# half on it, arxiv:3 not at all; arxiv:0 is on speech but from the day before. arxiv:3 is the only
# one in cs.RO, and arxiv:2's title block names DeepMind.
PAPERS = [
    (
        "arxiv:1",
        "2026-10-09",
        "Accent classification with DistilHuBERT",
        ["Ada Lovelace"],
        [1, 0, 0],
    ),
    ("arxiv:2", "2026-10-09", "Speech agents in the wild", ["Grace Hopper"], [1, 1, 0]),
    ("arxiv:3", "2026-10-09", "Robots that fold 100% of laundry", ["Alan Turing"], [0, 0, 1]),
    ("arxiv:0", "2026-10-08", "Accent classification, earlier", ["Ada Lovelace"], [1, 0, 0]),
]
SPEECH = [1.0, 0.0, 0.0]  # the speech topic's vector


def connect() -> psycopg.Connection:
    """search.connect, pointed at the test schema."""
    options = "-c search_path=home_test,public"
    return psycopg.connect(
        TEST_DATABASE_URL, row_factory=dict_row, autocommit=True, options=options
    )


@pytest.fixture
def db(monkeypatch):
    """The test schema with two days of papers, the API's tables, and embed replaced."""
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("DROP SCHEMA IF EXISTS home_test CASCADE")
        conn.execute("CREATE SCHEMA home_test")
    monkeypatch.setattr(search, "connect", connect)
    embedded = []
    monkeypatch.setattr(search, "embed_profile", lambda text: embedded.append(text) or SPEECH)
    with connect() as conn:
        conn.execute(SCHEMA)
        for item_id, day, title, authors, vector in PAPERS:
            categories = ["cs.RO"] if item_id == "arxiv:3" else ["cs.CL", "cs.AI"]
            conn.execute("INSERT INTO items VALUES (%s, %s, %s, 'An abstract.', %s, %s, %s)",
                         (item_id, day, title, day, categories, psycopg.types.json.Jsonb(
                             {"authors": authors, "primary_category": categories[0]})))  # fmt: skip
            block = f"{title}. {authors[0]}, " + (
                "Google DeepMind" if item_id == "arxiv:2" else "MIT"
            )
            conn.execute("INSERT INTO chunks VALUES (%s, %s, 0, %s, %s)",
                         (f"{item_id}#c0000", item_id, block, str(vector)))  # fmt: skip
        with TestClient(app):  # "with" runs the API's startup, which creates the tables
            pass
        conn.embedded = embedded
        yield conn
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA home_test CASCADE")


def test_texts_are_kept_once_per_paper(db):
    home.store_texts([("arxiv:1", "First headline", "First summary.")], "model-a")
    home.store_texts([("arxiv:1", "Second", "Second."), ("arxiv:2", "H", "S.")], "model-b")
    assert home.texts(["arxiv:1", "arxiv:2", "arxiv:3"]) == {
        "arxiv:1": ("First headline", "First summary."),
        "arxiv:2": ("H", "S."),
    }
    with pytest.raises(psycopg.errors.CheckViolation):
        home.store_texts([("arxiv:3", "", "S.")], "model-a")


def test_saved_papers_last_first_then_removed_and_deleted_with_the_user(db):
    home.save_paper(ADA, "arxiv:1")
    home.save_paper(ADA, "arxiv:2")
    home.save_paper(ADA, "arxiv:1")  # again: no change
    assert db.execute("SELECT user_id FROM users").fetchall() == [{"user_id": "uid-ada"}]
    assert home.saved_ids(ADA.id) == ["arxiv:2", "arxiv:1"]
    assert home.saved_ids(ADA.id, ["arxiv:1", "arxiv:3"]) == ["arxiv:1"]
    home.unsave_paper(ADA.id, "arxiv:2")
    assert home.saved_ids(ADA.id) == ["arxiv:1"]
    with db.transaction():
        home.delete_user(db, ADA.id)
    assert home.saved_ids(ADA.id) == []


def test_without_lane_as_tables_no_topics_are_followed(db):
    db.execute(NO_TOPICS)
    assert home.followed_topics(ADA.id) == []


def test_followed_topics_are_read_from_lane_as_tables(db):
    db.execute(TOPICS)
    db.execute("INSERT INTO user_topics VALUES ('uid-ada', 'speech'), ('uid-ada', 'agents')")
    followed = home.followed_topics(ADA.id)
    assert [t.name for t in followed] == ["LLM agents", "Speech recognition"]
    assert (followed[1].kind, followed[1].aliases) == ("area", ["ASR"])
    assert followed[1].model_dump() == {"id": "speech", "name": "Speech recognition"}


def test_an_area_is_embedded_with_no_connection_held(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    held = []

    @contextlib.contextmanager
    def counted():
        held.append(1)
        with connect() as conn:
            yield conn
        held.pop()

    def embed(text):
        assert not held, "a database connection is held while embed wakes up"
        return SPEECH

    monkeypatch.setattr(search, "connect", counted)
    monkeypatch.setattr(search, "embed_profile", embed)
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    assert home.topics_on(["arxiv:1"], [speech]) == {"arxiv:1": [speech]}


def test_an_area_is_compared_with_a_days_papers_once(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    ids = ["arxiv:1", "arxiv:2", "arxiv:3"]
    assert home.topics_on(ids, [speech]) == {"arxiv:1": [speech], "arxiv:2": [speech]}
    assert home.topics_on(ids, [speech]) == {"arxiv:1": [speech], "arxiv:2": [speech]}
    assert db.embedded == ["Speech recognition, ASR"]  # once for the day, with its other names
    scores = db.execute("SELECT item_id, score FROM item_topics ORDER BY score DESC").fetchall()
    # The day's papers only, all kept, each with its closest chunk's similarity.
    assert [(r["item_id"], round(r["score"], 3)) for r in scores] == [
        ("arxiv:1", 1.0), ("arxiv:2", 0.707), ("arxiv:3", 0.0)
    ]  # fmt: skip


def test_items_loaded_later_the_same_day_get_their_topics(db, monkeypatch):
    """An announcement loaded after the day's papers, by another run of index, is compared too."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    robotics = home.Topic(id="cs.RO", name="Robotics", kind="category")
    assert home.topics_on(["arxiv:1"], [speech, robotics]) == {"arxiv:1": [speech]}
    db.execute("INSERT INTO items (item_id, day, title, abstract, published_at, categories, "
               "details, kind, source, run_id) VALUES ('lab:asr', '2026-10-09', 'ASR news', 'A.', "
               "'2026-10-09', '{cs.RO}', '{}', 'announcement', 'lab', 'index-2')")  # fmt: skip
    db.execute("INSERT INTO chunks VALUES ('lab:asr#c0000', 'lab:asr', 0, 'ASR news', '[1,0,0]')")
    found = home.topics_on(["arxiv:1", "lab:asr"], [speech, robotics])
    assert found["arxiv:1"] == [speech] and {t.id for t in found["lab:asr"]} == {"speech", "cs.RO"}
    assert db.embedded == ["Speech recognition, ASR"] * 2  # once per load
    runs = db.execute("SELECT topic_id, run_id FROM topic_runs ORDER BY 1, 2").fetchall()
    assert [(r["topic_id"], r["run_id"]) for r in runs] == [
        ("cs.RO", "index-1"), ("cs.RO", "index-2"), ("speech", "index-1"), ("speech", "index-2")
    ]  # fmt: skip


def test_a_load_not_on_the_page_is_not_compared(db, monkeypatch):
    """Two loads of 10/09 exist; only the picks' load is compared, by every kind of topic."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    db.execute("INSERT INTO items (item_id, day, title, abstract, published_at, categories, "
               "details, kind, source, run_id) VALUES ('lab:asr', '2026-10-09', 'ASR news', 'A.', "
               "'2026-10-09', '{cs.RO}', '{}', 'announcement', 'lab', 'index-2')")  # fmt: skip
    db.execute("INSERT INTO chunks VALUES ('lab:asr#c0000', 'lab:asr', 0, "
               "'ASR news from Google DeepMind', '[1,0,0]')")  # fmt: skip
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    robotics = home.Topic(id="cs.RO", name="Robotics", kind="category")
    deepmind = home.Topic(id="deepmind", name="Google DeepMind", kind="lab", aliases=["DeepMind"])
    home.topics_on(["arxiv:1"], [speech, robotics, deepmind])
    tagged = db.execute("SELECT DISTINCT item_id FROM item_topics").fetchall()
    assert "lab:asr" not in {r["item_id"] for r in tagged}


def test_an_older_days_item_is_compared_with_its_own_days_load(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    assert home.topics_on(["arxiv:0"], [speech]) == {"arxiv:0": [speech]}
    days = db.execute("SELECT DISTINCT day FROM topic_runs").fetchall()
    assert [str(r["day"]) for r in days] == ["2026-10-08"]  # 10/09's load waits for its picks


def test_an_item_older_than_the_window_keeps_its_topics_without_embed(db, monkeypatch):
    """Its page opens with the topics it has, even with embed down: nothing is compared."""
    monkeypatch.setenv("SEARCH_MODE", "live")
    db.execute("INSERT INTO items (item_id, day, title, abstract, published_at, categories) "
               "VALUES ('arxiv:old', '2026-10-02', 'Old', 'A.', '2026-10-02', '{cs.CL}')")  # fmt: skip
    db.execute("INSERT INTO chunks VALUES ('arxiv:old#c0000', 'arxiv:old', 0, 'Old.', '[1,0,0]')")
    db.execute("INSERT INTO item_topics VALUES ('speech', 'arxiv:old', 0.9)")

    def down(text):
        raise search.Unavailable("embed is down")

    monkeypatch.setattr(search, "embed_profile", down)
    speech = home.Topic(id="speech", name="Speech recognition", aliases=["ASR"])
    robotics = home.Topic(id="cs.RO", name="Robotics", kind="category")
    assert home.topics_on(["arxiv:old"], [speech, robotics]) == {"arxiv:old": [speech]}
    assert db.execute("SELECT count(*) AS n FROM topic_runs").fetchone()["n"] == 0
    db.execute(TOPICS)
    db.execute("INSERT INTO user_topics VALUES ('dev-user', 'speech')")
    response = TestClient(app).get("/items/arxiv:old")  # the item page, which made the 503
    assert response.status_code == 200 and response.json()["topics"][0]["id"] == "speech"


def test_categories_and_labs_are_matched_without_embeddings(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    robotics = home.Topic(id="cs.RO", name="Robotics", kind="category")
    deepmind = home.Topic(id="deepmind", name="Google DeepMind", kind="lab", aliases=["DeepMind"])
    found = home.topics_on(["arxiv:1", "arxiv:2", "arxiv:3"], [robotics, deepmind])
    assert found == {"arxiv:3": [robotics], "arxiv:2": [deepmind]}
    assert db.embedded == []


def test_an_announcements_takeaways_are_kept_once(db, monkeypatch):
    points = ["One.", "Two.", "Three."]
    home.store_announcement_texts([("lab:1", "H", "S.", points)], "model-a")
    home.store_announcement_texts([("lab:1", "H2", "S2.", points)], "model-b")
    home.store_texts([("arxiv:1", "A paper", "Its summary.")], "model-a")
    assert home.texts(["lab:1"]) == {"lab:1": ("H", "S.")}
    # Texts written as a paper's, before announcements had their own, are replaced once.
    home.store_texts([("lab:old", "Paper-style", "Summary.")], "model-a")
    home.store_announcement_texts([("lab:old", "New", "S.", points)], "model-b")
    assert home.texts(["lab:old"]) == {"lab:old": ("New", "S.")}
    assert home.announcement_texts(["lab:1", "arxiv:1"]) == {"lab:1": points}
    assert home.announcement_texts([]) == {}
    with pytest.raises(psycopg.errors.CheckViolation):  # 3 or 4 points
        home.store_announcement_texts([("lab:2", "H", "S.", ["One."])], "m")


def test_rejected_answers_are_counted_per_item_across_copies_of_the_api(db):
    home.record_failure(["lab:1", "lab:2"])
    assert home.failed(["lab:1", "lab:2", "lab:3"]) == set()
    home.record_failure(["lab:1"])
    assert home.failed(["lab:1", "lab:2", "lab:3"]) == {"lab:1"}  # TEXT_TRIES = 2
    assert home.failed([]) == set()
    home.record_failure([])


def test_the_tables_are_made_again_without_altering_item_texts(db):
    """A later start finds the takeaways column and only reads the catalog: no ALTER, no lock."""
    with TestClient(app):
        pass
    columns = db.execute("SELECT count(*) AS n FROM information_schema.columns WHERE "
                         "table_schema = 'home_test' AND table_name = 'item_texts' AND "
                         "column_name = 'takeaways'").fetchone()["n"]  # fmt: skip
    assert columns == 1


def test_an_announcements_text_is_its_chunks_in_order(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    db.execute("INSERT INTO chunks VALUES ('arxiv:1#c0001', 'arxiv:1', 1, 'Second.', '[1,0,0]')")
    item = Item(id="arxiv:1", kind="announcement", source="lab", url="https://lab.example/1",
                section="relevant", category="", title="T", authors=[], summary="",
                description="", abstract="Lead.")  # fmt: skip
    assert home.body(item).endswith("MIT\n\nSecond.")
    assert home.body(item.model_copy(update={"id": "lab:none"})) == "Lead."  # no chunks


def test_a_papers_texts_are_claimed_by_one_call_at_a_time(db):
    first, second = uuid.uuid4(), uuid.uuid4()
    assert sorted(home.claim(["arxiv:1", "arxiv:2", "arxiv:1"], first)) == ["arxiv:1", "arxiv:2"]
    assert home.claim(["arxiv:1", "arxiv:2", "arxiv:3"], second) == ["arxiv:3"]
    home.release(second)  # its own claim only
    assert home.claim(["arxiv:1", "arxiv:3"], second) == ["arxiv:3"]
    home.release(first)
    assert home.claim(["arxiv:1"], second) == ["arxiv:1"]


def test_of_many_calls_claiming_a_paper_at_once_one_gets_it(db):
    with ThreadPoolExecutor(max_workers=8) as pool:
        got = list(pool.map(lambda _: home.claim(["arxiv:1"], uuid.uuid4()), range(8)))
    assert sorted(got) == [[]] * 7 + [["arxiv:1"]]


def test_a_claim_left_by_a_stopped_call_is_taken_over(db):
    stopped, next_call = uuid.uuid4(), uuid.uuid4()
    home.claim(["arxiv:1", "arxiv:2"], stopped)
    db.execute("UPDATE item_text_claims SET claimed_at = now() - make_interval(secs => %s) "
               "WHERE item_id = 'arxiv:1'", (home.CLAIM_SECONDS + 1,))  # fmt: skip
    assert home.claim(["arxiv:1", "arxiv:2"], next_call) == ["arxiv:1"]  # arxiv:2's still holds
    home.release(stopped)  # the stopped call ends after all: it can't drop the claim it lost
    owners = db.execute("SELECT item_id, owner FROM item_text_claims").fetchall()
    assert owners == [{"item_id": "arxiv:1", "owner": next_call}]


def test_two_calls_at_once_pay_gemini_once(db, monkeypatch):
    """A second page asks for the same papers while Gemini is writing them for the first, as on
    another copy of the API: it writes nothing, and the first call's texts are kept."""
    # kind, source and url: what an item also carries once the app shows more than arXiv papers.
    papers = [Item(id=f"arxiv:{n}", section="relevant", category="cs.CL", title="T", authors=[],
                   summary="", description="", abstract="A.", kind="paper", source="arxiv",
                   url=f"https://arxiv.org/abs/{n}") for n in (1, 2)]  # fmt: skip
    calls, meanwhile = [], []

    def gemini(use, contents, **kwargs):
        calls.append([p["id"] for p in json.loads(contents)])
        if len(calls) == 1:
            meanwhile.append(home.write_texts(papers))  # the second page, mid-call
        answers = [{"id": i, "headline": "H", "summary": "S."} for i in calls[-1]]
        return json.dumps({"papers": answers})

    monkeypatch.setattr(llm, "generate", gemini)
    assert home.write_texts(papers) == 2
    assert calls == [["arxiv:1", "arxiv:2"]] and meanwhile == [0]
    assert db.execute("SELECT count(*) AS n FROM item_text_claims").fetchone()["n"] == 0
    # A third page, once the first call ended: the texts are there, so nothing is asked.
    assert home.write_texts(papers) == 0 and len(calls) == 1


def test_only_the_front_pages_items_get_texts(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    db.execute("INSERT INTO items (item_id, day, title, abstract, published_at, categories) "
               "VALUES ('arxiv:old', '2026-10-02', 'Old', 'A.', '2026-10-02', '{}')")  # fmt: skip
    # The window: 10/03 to 10/09. A week and a day old, or unknown: no texts.
    assert home.in_window(["arxiv:0", "arxiv:1", "arxiv:old", "arxiv:9"]) == ["arxiv:0", "arxiv:1"]


def test_topics_are_not_compared_in_mock_mode(db):
    assert home.topics_on(["arxiv:1"], [home.Topic(id="speech", name="Speech")]) == {}
    assert db.embedded == []


def test_search_finds_titles_authors_and_topics_over_every_day(db):
    assert home.matching_ids("accent classification") == ["arxiv:1", "arxiv:0"]  # newest first
    assert home.matching_ids("Accents") == ["arxiv:1", "arxiv:0"]  # stemmed words
    assert home.matching_ids("lovelace") == ["arxiv:1", "arxiv:0"]
    assert home.matching_ids("100%") == ["arxiv:3"]
    assert home.matching_ids("%") == []  # a character, not a wildcard that would match them all
    db.execute(NO_TOPICS)
    assert home.matching_ids("speech recognition") == []  # no topics table yet
    db.execute(TOPICS)
    assert home.matching_ids("robotics") == ["arxiv:3"]  # an arXiv category, by its name
    assert home.matching_ids("cs.ro") == ["arxiv:3"]  # or its code
    db.execute(
        "INSERT INTO item_topics VALUES ('speech', 'arxiv:1', 0.9), ('speech', 'arxiv:3', 0.1)"
    )
    assert home.matching_ids("speech recognition") == ["arxiv:1"]
    assert home.matching_ids("asr") == ["arxiv:1"]  # an area's other name


def test_the_routes_save_and_search_in_live_mode(db, monkeypatch):
    monkeypatch.setenv("SEARCH_MODE", "live")
    client = TestClient(app)
    assert client.put("/saved/arxiv:2").status_code == 204
    assert client.put("/saved/arxiv:9").status_code == 404
    [saved] = client.get("/saved").json()["items"]
    assert (saved["id"], saved["headline"], saved["saved"]) == ("arxiv:2", saved["title"], True)
    found = client.post("/search/papers", json={"q": "Hopper"}).json()["items"]
    assert [(item["id"], item["saved"]) for item in found] == [("arxiv:2", True)]
