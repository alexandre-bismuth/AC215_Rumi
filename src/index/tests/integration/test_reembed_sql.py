"""Tests for changing the model (--reembed, then --switch) on a real Postgres with pgvector, with
the item vectors that go with it.

They need a database: CI starts one (.github/workflows/ci.yml). Locally, they are skipped unless
TEST_DATABASE_URL is set, e.g. with a throwaway container:
    docker run --rm -d --name rumi-test-db -e POSTGRES_PASSWORD=test -p 127.0.0.1:5433:5432 \\
        pgvector/pgvector:0.8.5-pg17
    TEST_DATABASE_URL=postgresql://postgres:test@localhost:5433/postgres uv run pytest
Everything is created in its own schema, dropped at the end.
"""

import json
import os
import shutil
from datetime import UTC, date, datetime

import main
import numpy as np
import psycopg
import pytest
from day import NEWS, chunk, item, paper, write_news
from pgvector.psycopg import register_vector
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.schemas import Chunk, Item

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
REAL_CONNECT = psycopg.connect  # main's is replaced below, and it is the same module
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")

DAY = date(2026, 10, 9)
BASE = main.LABEL
NEW = "rumi-embedder@20261203-test"
SCHEMA_PATH = "-c search_path=reembed_test,public"


def unit(axis: int) -> np.ndarray:
    """A vector pointing along one axis: base vectors along 0, the new model's along 1."""
    vector = np.zeros(main.DIMENSIONS, dtype=np.float32)
    vector[axis] = 1
    return vector


def connect(url=None, password=None) -> psycopg.Connection:
    """main's connection, pointed at the test schema."""
    return REAL_CONNECT(TEST_DATABASE_URL, options=SCHEMA_PATH)


@pytest.fixture
def database(tmp_path, monkeypatch):
    """One day indexed with the base model: 1 paper, 5 chunks, vectors along axis 0."""
    with REAL_CONNECT(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")  # in public, before the schema
        conn.execute("DROP SCHEMA IF EXISTS reembed_test CASCADE")
        conn.execute("CREATE SCHEMA reembed_test")
    monkeypatch.setattr(main.psycopg, "connect", connect)
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    (tmp_path / "postgres_password").write_text("unused\n")
    monkeypatch.setattr(main, "PASSWORD_FILE", str(tmp_path / "postgres_password"))
    monkeypatch.setattr(main, "EMBED_URL", "")

    item = Item(item_id="arxiv:2610.13672", kind="paper", source="arxiv", title="A title",
                text="An abstract", url="https://arxiv.org/abs/2610.13672",
                published_at=datetime(2026, 10, 9, tzinfo=UTC),
                ingested_at=datetime(2026, 10, 13, tzinfo=UTC), run_id="ingest-x")  # fmt: skip
    chunks = [Chunk(chunk_id=f"arxiv:2610.13672#c{n:04d}", item_id=item.item_id, ord=n,
                    section_path=["Intro"], text=f"text {n}", text_for_embedding=f"text {n}",
                    n_tokens=2, run_id="process-x") for n in range(5)]  # fmt: skip
    write_jsonl(paths.items_file("arxiv", DAY), [item])
    write_jsonl(paths.chunks_file("arxiv", DAY), chunks)
    write_jsonl(paths.figures_file("arxiv", DAY), [])
    monkeypatch.setattr(main, "embed", lambda chunks: [unit(0) for _ in chunks])
    assert main.run_day(DAY) == []  # every source loaded
    yield
    with REAL_CONNECT(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA reembed_test CASCADE")


class NewModel:
    """Stands in for the new model on CPU: vectors along axis 1. Fails on call `fail_on`."""

    def __init__(self, fail_on: int | None = None):
        self.texts, self.calls, self.fail_on = [], 0, fail_on

    def encode(self, texts, **options):
        self.calls += 1
        if self.calls == self.fail_on:
            raise RuntimeError("embed went away")
        self.texts += texts
        return np.stack([unit(1) for _ in texts])


def vectors(which: str) -> list:
    """Each chunk's vector, live or in chunk_vectors_next (None: none yet): the axis it points
    along."""
    table = (
        "chunks c"
        if which == "live"
        else "chunks c LEFT JOIN chunk_vectors_next n USING (chunk_id)"
    )
    column = "c.embedding" if which == "live" else "n.embedding"
    with connect() as conn:
        register_vector(conn)  # vectors come back as pgvector Vectors, not text
        query = f"SELECT {column} FROM {table} ORDER BY chunk_id"
        return [None if v is None else int(np.argmax(v.to_numpy())) for (v,) in conn.execute(query)]


def labels() -> tuple:
    with connect() as conn:
        return main.column_model(conn, "embedding"), main.column_model(conn, "embedding", main.NEXT)


def chunks_rows_written() -> list:
    """The transaction that last wrote each chunk's row (xmin): any update changes it."""
    with connect() as conn:
        return conn.execute("SELECT xmin::text FROM chunks ORDER BY chunk_id").fetchall()


def item_vectors() -> dict:
    """The paper's item vector for each model: the axis it points along."""
    with connect() as conn:
        register_vector(conn)
        rows = conn.execute("SELECT model, embedding FROM item_vectors ORDER BY model")
        return {model: int(np.argmax(v.to_numpy())) for model, v in rows}


def no_vector_index() -> bool:
    """Half-precision vectors kept in the row, no vector index: one would be half the database."""
    with connect() as conn:
        types = dict(conn.execute(main.COLUMN_TYPES).fetchall())
        assert conn.execute(main.NOT_PLAIN).fetchall() == []
        indexes = conn.execute("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks'")
        hnsw = [d for (d,) in indexes if "hnsw" in d]
    return types["embedding"] == "halfvec" and "embedding_next" not in types and not hnsw


def test_the_first_day_names_the_live_model(database):
    assert labels() == (BASE, None)
    assert item_vectors() == {BASE: 0} and no_vector_index()


def test_reembed_fills_the_side_table_and_writes_no_chunk(database, monkeypatch):
    model = NewModel()
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: model)
    written = chunks_rows_written()
    main.reembed()
    assert chunks_rows_written() == written  # no row of chunks written again: no dead copies
    assert vectors("live") == [0] * 5
    assert vectors("next") == [1] * 5
    assert labels() == (BASE, NEW)
    assert item_vectors() == {BASE: 0}  # the new model's come with --switch
    # The text embedded is the stored prefix, a line break, then the text: here the text alone.
    assert model.texts == [f"text {n}" for n in range(5)]


def test_a_stopped_reembed_resumes_where_it_was(database, monkeypatch):
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "REQUEST_SIZE", 2)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel(fail_on=2))
    with pytest.raises(RuntimeError, match="embed went away"):
        main.reembed()
    assert vectors("next") == [1, 1, None, None, None]  # the first batch was kept
    model = NewModel()
    monkeypatch.setattr(main, "cpu_model", lambda: model)
    main.reembed()
    assert model.texts == ["text 2", "text 3", "text 4"]  # only what was missing
    assert vectors("next") == [1] * 5


class BaseModel(NewModel):
    """Stands in for the base model again: vectors along axis 0."""

    def encode(self, texts, **options):
        self.texts += texts
        return np.stack([unit(0) for _ in texts])


def test_switch_puts_the_new_vectors_live_and_empties_the_side_table(database, monkeypatch):
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel())
    main.reembed()
    main.switch()
    assert vectors("live") == [1] * 5 and vectors("next") == [None] * 5
    assert labels() == (NEW, None)
    # The paper's item vector from the new vectors; the base one stays too.
    assert item_vectors() == {BASE: 0, NEW: 1} and no_vector_index()
    # A day indexed now must use the new model.
    monkeypatch.setattr(main, "LABEL", BASE)
    with pytest.raises(RuntimeError, match=f"come from {NEW}"):
        main.run_day(DAY)
    with pytest.raises(RuntimeError, match="run --reembed first"):
        main.switch()  # nothing to go back to
    # Going back: re-embed with the base model, then switch.
    monkeypatch.setattr(main, "cpu_model", lambda: BaseModel())
    main.reembed()
    main.switch()
    assert vectors("live") == [0] * 5 and labels() == (BASE, None)
    assert item_vectors() == {BASE: 0, NEW: 1} and no_vector_index()


def test_switch_refuses_while_chunks_lack_a_new_vector(database, monkeypatch):
    with pytest.raises(RuntimeError, match="run --reembed first"):
        main.switch()
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "REQUEST_SIZE", 2)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel(fail_on=2))
    with pytest.raises(RuntimeError):
        main.reembed()
    with pytest.raises(RuntimeError, match="3 chunks have no .* vector yet"):
        main.switch()
    assert vectors("live") == [0] * 5  # nothing changed
    assert item_vectors() == {BASE: 0}


def test_reembed_with_another_model_starts_over(database, monkeypatch):
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel())
    main.reembed()
    model = NewModel()
    monkeypatch.setattr(main, "LABEL", "rumi-embedder@20261204-other")
    monkeypatch.setattr(main, "cpu_model", lambda: model)
    main.reembed()  # NEW's vectors are not the other model's: all five again
    assert len(model.texts) == 5
    assert labels() == (BASE, "rumi-embedder@20261204-other")


def test_reembed_drops_the_item_vectors_of_a_model_no_column_holds(database, monkeypatch):
    with connect() as conn:  # an item whose chunks are gone, embedded under an older model
        conn.execute("INSERT INTO item_vectors SELECT item_id, 'old@1', day, embedding"
                     " FROM item_vectors")  # fmt: skip
    assert item_vectors() == {BASE: 0, "old@1": 0}
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel())
    main.reembed()
    assert item_vectors() == {BASE: 0}  # --switch can go back to BASE, never to old@1


def test_an_item_whose_chunks_are_gone_keeps_only_its_old_models_vector(database, monkeypatch):
    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: NewModel())
    main.reembed()
    with connect() as conn:  # the daily run's delete step, between the re-embed and the switch
        conn.execute("DELETE FROM chunks")
    main.switch()
    assert item_vectors() == {BASE: 0}  # nothing to compute NEW's from: searches skip it


def test_reembed_through_embeds_next_revision_records_it_in_the_manifest(
    database, tmp_path, monkeypatch
):
    # In promote.yml the new model is served by a Cloud Run revision with no traffic.
    health = {"device": "cuda", "gpu": "NVIDIA L4", "git_commit": "927c0c0"}
    requests = []

    def call(client, method, path, json):
        requests.append(json)
        return {"vectors": [unit(1).tolist() for _ in json["texts"]]}

    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "EMBED_URL", "https://next---embed.test")
    monkeypatch.setattr(main, "check_embed", lambda client: health)
    monkeypatch.setattr(main, "call", call)
    main.reembed()
    assert vectors("next") == [1] * 5
    assert [r["kind"] for r in requests] == ["document"]
    manifests = [json.loads(p.read_text()) for p in (tmp_path / "manifests" / "index").glob("*")]
    (manifest,) = [m for m in manifests if m["params"].get("mode") == "reembed"]
    assert manifest["params"]["embedder"] == {"url": "https://next---embed.test", "device": "cuda",
                                              "gpu": "NVIDIA L4", "code_version": "927c0c0"}  # fmt: skip
    assert manifest["outputs"] == [{"table": "chunk_vectors_next", "records": 5}]


def connect_waiting(ms: int):
    """main.connect for another session, which gives up waiting for a lock after `ms`: a test
    fails rather than hangs on a lock it holds itself."""
    return lambda: REAL_CONNECT(TEST_DATABASE_URL, options=f"{SCHEMA_PATH} -c lock_timeout={ms}")


def rows_of(source: str) -> list:
    """A source's chunks, with the run that loaded each."""
    query = "SELECT chunk_id, c.run_id FROM chunks c JOIN items USING (item_id) WHERE source = %s"
    with connect() as conn:
        return conn.execute(query + " ORDER BY 1", (source,)).fetchall()


def test_a_switch_while_a_source_is_embedded_fails_that_source_and_mixes_nothing(
    database, monkeypatch, caplog, tmp_path
):
    # A second source on the same day, loaded with the base model: the rows it must keep.
    write_news([item(NEWS, "announcement")], [chunk(n, NEWS) for n in range(2)])
    assert main.run_day(DAY) == []
    arxiv, news = rows_of("arxiv"), rows_of("labnews")

    def embed(chunks):  # the daily run, still set to the base model
        if chunks[0].item_id == NEWS:  # arXiv is loaded; meanwhile the new model goes live
            with monkeypatch.context() as patch:
                patch.setattr(main, "connect", connect_waiting(2000))
                patch.setattr(main, "LABEL", NEW)
                patch.setattr(main, "cpu_model", lambda: NewModel())
                main.reembed()
                main.switch()
        return [unit(0) for _ in chunks]

    monkeypatch.setattr(main, "embed", embed)
    shutil.rmtree(tmp_path / "derived" / "vectors")  # embedded again, not read back
    assert main.run_day(DAY) == ["labnews"]
    assert f"labnews not loaded: the database's vectors come from {NEW}" in caplog.text
    assert rows_of("arxiv") != arxiv  # loaded again, before the switch
    assert rows_of("labnews") == news  # its old rows, untouched
    assert labels() == (NEW, None)
    assert set(vectors("live")) == {1}  # no base vector under the new model's name


def test_a_switch_waits_while_a_source_is_being_loaded(database, monkeypatch):
    with monkeypatch.context() as patch:  # the new model's vectors, ready to switch to
        patch.setattr(main, "LABEL", NEW)
        patch.setattr(main, "cpu_model", lambda: NewModel())
        main.reembed()
    # The next day: its DELETE finds no rows, so it would take no lock on chunks by itself.
    next_day, paper_id = date(2026, 10, 10), "arxiv:2610.20000"
    write_jsonl(paths.items_file("arxiv", next_day), [paper(paper_id)])
    write_jsonl(paths.chunks_file("arxiv", next_day), [chunk(0, paper_id)])
    write_jsonl(paths.figures_file("arxiv", next_day), [])
    item_row, waited = main.item_row, []

    def switch_meanwhile(*args):  # called in arXiv's transaction, before its inserts
        with monkeypatch.context() as patch:
            patch.setattr(main, "connect", connect_waiting(200))
            with pytest.raises(psycopg.errors.LockNotAvailable):
                main.switch()
        waited.append(args[0].item_id)
        return item_row(*args)

    monkeypatch.setattr(main, "item_row", switch_meanwhile)
    assert main.run_day(next_day) == []
    assert waited == [paper_id] and labels() == (BASE, NEW)
    # Once that transaction has ended, the switch goes through (the new passage re-embedded).
    with monkeypatch.context() as patch:
        patch.setattr(main, "LABEL", NEW)
        patch.setattr(main, "cpu_model", lambda: NewModel())
        main.reembed()
    main.switch()
    assert labels() == (NEW, None) and set(vectors("live")) == {1}


def test_a_chunk_deleted_while_its_batch_is_embedded_is_skipped(database, monkeypatch):
    class DeletingModel(NewModel):
        def encode(self, texts, **options):  # meanwhile, the prune deletes one of them
            with REAL_CONNECT(TEST_DATABASE_URL, options=SCHEMA_PATH, autocommit=True) as other:
                other.execute("DELETE FROM chunks WHERE chunk_id = 'arxiv:2610.13672#c0002'")
            return super().encode(texts, **options)

    monkeypatch.setattr(main, "LABEL", NEW)
    monkeypatch.setattr(main, "cpu_model", lambda: DeletingModel())
    main.reembed()  # no ForeignKeyViolation
    assert vectors("next") == [1] * 4  # the four chunks left
