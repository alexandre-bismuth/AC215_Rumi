"""index's unit tests, with a fake database. run_day's run on the made-up day of day.py; the
same day on a real Postgres is in tests/integration/.
"""

import contextlib
import json
from datetime import UTC, date, datetime

import google.oauth2.credentials
import httpx
import main
import numpy as np
import psycopg
import pytest
from day import DAY, NEWS, chunk, item, write_news
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.schemas import Figure, Item, PaperDetails


def test_an_item_row_carries_its_categories_for_filters():
    item = Item(
        item_id="arxiv:2610.13672",
        kind="paper",
        source="arxiv",
        title="A title",
        text="An abstract",
        url="https://arxiv.org/abs/2610.13672",
        published_at=datetime(2026, 10, 9, tzinfo=UTC),
        ingested_at=datetime(2026, 10, 13, tzinfo=UTC),
        run_id="ingest_papers-20261013T000000Z",
        details=PaperDetails(
            authors=["A. Author"],
            categories=["cs.CL", "cs.LG"],
            primary_category="cs.CL",
            version=1,
            updated_at=datetime(2026, 10, 9, tzinfo=UTC),
            fulltext_format="html",
            license=None,
        ),
    )
    row = main.item_row(item, date(2026, 10, 9), "index-x")
    assert row[0] == "arxiv:2610.13672"
    assert row[8] == ["cs.CL", "cs.LG"]
    assert row[9].obj["authors"] == ["A. Author"]  # details are stored as jsonb


def test_only_figures_with_a_url_are_loaded_with_their_number():
    def figure(number: int, url: str | None = None, path: str | None = None) -> Figure:
        return Figure(figure_id=f"arxiv:2610.13672#fig{number}", item_id="arxiv:2610.13672",
                      caption=f"Figure {number}: a plot.", url=url, path=path,
                      run_id="process_papers-20261013T000000Z")  # fmt: skip

    url = "https://arxiv.org/html/2610.13672v1/x12.png"
    figures = [figure(12, url=url), figure(2, path="derived/figures/arxiv/2610.13672/fig2.svg")]
    rows = main.figure_rows(figures, "index-x")
    # The SVG drawn inside the page has no URL yet, so the page couldn't show it.
    assert rows == [("arxiv:2610.13672#fig12", "arxiv:2610.13672", 12, "Figure 12: a plot.", url,
                     "index-x")]  # fmt: skip


HEALTH = {"model": main.MODEL, "model_revision": main.MODEL_REVISION, "device": "cuda",
          "dtype": "bfloat16", "gpu": "NVIDIA L4", "git_commit": "927c0c0"}  # fmt: skip


def embed_client(handler) -> httpx.Client:
    return httpx.Client(base_url="https://embed.test", transport=httpx.MockTransport(handler))


def test_remote_embedding_sends_requests_of_at_most_256_documents_and_keeps_their_order(
    monkeypatch,
):
    monkeypatch.setattr(main.time, "sleep", lambda s: None)
    requests, calls = [], []

    def handler(request):
        if request.url.path == "/health":
            return httpx.Response(200, json=HEALTH)
        calls.append(request)
        if len(calls) == 2:
            return httpx.Response(503)  # Cloud Run briefly unavailable: retried
        body = json.loads(request.content)
        requests.append(body)
        # Each vector holds its chunk's number, to check the order.
        vectors = [[float(text.split()[-1])] for text in body["texts"]]
        return httpx.Response(200, json={"vectors": vectors})

    vectors, health = main.embed_remote([chunk(n) for n in range(600)], embed_client(handler))
    assert [len(r["texts"]) for r in requests] == [256, 256, 88]
    assert {r["kind"] for r in requests} == {"document"}
    assert [float(v[0]) for v in vectors] == list(range(600))
    assert {v.dtype for v in vectors} == {np.dtype(np.float32)}  # arrays, not lists
    assert health["gpu"] == "NVIDIA L4"


def test_remote_embedding_refuses_another_model():
    def handler(request):
        return httpx.Response(200, json=HEALTH | {"model_revision": "main"})

    with pytest.raises(RuntimeError, match="set EMBED_MODEL and EMBED_MODEL_REVISION"):
        main.embed_remote([chunk(0)], embed_client(handler))


def test_an_item_without_details_gets_empty_details_never_null():
    item = Item(item_id="arxiv:2610.13672", kind="paper", source="arxiv", title="A title",
                text="An abstract", url="https://arxiv.org/abs/2610.13672",
                published_at=datetime(2026, 10, 9, tzinfo=UTC),
                ingested_at=datetime(2026, 10, 13, tzinfo=UTC),
                run_id="ingest_papers-20261013T000000Z")  # fmt: skip
    row = main.item_row(item, date(2026, 10, 9), "index-x")
    assert row[8] == [] and row[9].obj == {}


def test_every_request_to_embed_gets_a_fresh_token(monkeypatch):
    # A token lasts 1 h: a long day must not keep using the first one.
    tokens = iter(["first", "second"])
    monkeypatch.setattr(main, "embed_token", lambda: next(tokens))
    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={})

    client = httpx.Client(base_url="https://embed.test", auth=main.add_token,
                          transport=httpx.MockTransport(handler))  # fmt: skip
    client.get("/health")
    client.get("/health")
    assert seen == ["Bearer first", "Bearer second"]


def test_the_model_comes_from_the_environment(monkeypatch):
    # Promoting a fine-tuned model: embed and index get the same two settings.
    import importlib

    monkeypatch.setenv("EMBED_MODEL", "/app/embed/model")
    monkeypatch.setenv("EMBED_MODEL_REVISION", "20261107-120000-abc1234")
    try:
        configured = importlib.reload(main)
        assert (configured.MODEL, configured.MODEL_REVISION) == (
            "/app/embed/model", "20261107-120000-abc1234")  # fmt: skip
        # An empty line in .env (EMBED_MODEL=) means the base model, as when unset.
        monkeypatch.setenv("EMBED_MODEL", "")
        monkeypatch.setenv("EMBED_MODEL_REVISION", "")
        configured = importlib.reload(main)
        assert (configured.MODEL, configured.MODEL_REVISION) == (
            main.BASE_MODEL,
            main.BASE_REVISION,
        )
    finally:
        monkeypatch.delenv("EMBED_MODEL")
        monkeypatch.delenv("EMBED_MODEL_REVISION")
        importlib.reload(main)


def test_embed_unreachable_three_times_stops_the_run(monkeypatch):
    waits = []
    monkeypatch.setattr(main.time, "sleep", waits.append)

    def handler(request):
        raise httpx.ConnectError("no route to host", request=request)

    with pytest.raises(RuntimeError, match="failed 3 times"):
        main.call(embed_client(handler), "GET", "/health")
    assert waits == [10, 20, 30]  # a longer wait after each failure


def test_a_teammates_own_login_gives_its_identity_token(monkeypatch):
    # gcloud auth application-default login: refreshing it also returns an identity token.
    class OwnLogin(google.oauth2.credentials.Credentials):
        refreshed = False

        def refresh(self, request):  # the real one asks Google
            self.refreshed = True

    login = OwnLogin(token=None, id_token="teammate-token")
    monkeypatch.setattr(main.google.auth, "default", lambda: (login, "rumi-ac215"))
    assert main.embed_token() == "teammate-token"
    assert login.refreshed


def test_a_service_account_asks_for_a_token_for_embeds_address(monkeypatch):
    # Cloud Run accepts a token only if it was issued for the service's own address.
    monkeypatch.setattr(main, "EMBED_URL", "https://embed.test")
    monkeypatch.setattr(main.google.auth, "default", lambda: (object(), "rumi-ac215"))
    monkeypatch.setattr(main.id_token, "fetch_id_token",
                        lambda request, audience: f"token for {audience}")  # fmt: skip
    assert main.embed_token() == "token for https://embed.test"


def test_cpu_embedding_uses_the_pinned_model_in_float32_and_unit_vectors(monkeypatch):
    models = []

    class FakeModel:  # stands in for SentenceTransformer, so nothing is downloaded
        def __init__(self, name, revision, device, model_kwargs):
            self.loaded_with = (name, revision, device, model_kwargs)
            models.append(self)

        def encode(self, texts, **options):
            self.texts, self.options = texts, options
            return np.array([[float(text.split()[-1])] for text in texts], dtype=np.float32)

    monkeypatch.setattr(main, "SentenceTransformer", FakeModel)
    vectors = main.embed([chunk(n) for n in range(3)])
    (model,) = models
    assert model.loaded_with == (main.MODEL, main.MODEL_REVISION, "cpu",
                                 {"dtype": main.torch.float32})  # fmt: skip
    assert model.max_seq_length == 512
    # Documents go in as they are: only queries get Qwen3's instruction.
    assert model.texts == [chunk(n).text_for_embedding for n in range(3)]
    assert model.options["normalize_embeddings"] is True and "prompt_name" not in model.options
    assert [float(v[0]) for v in vectors] == [0, 1, 2]


# run_day, on a day in a temporary data folder and a fake database.


class FakeConnection:
    """The parts of a psycopg connection run_day uses. Records each statement with its
    parameters (or rows), and the transaction it ran in (0: none). Answers the query for a
    column's model from `labels`, which naming the live column fills."""

    def __init__(self, password: str, refused: str | None = None, labels: dict | None = None):
        self.password, self.refused, self.statements = password, refused, []
        self.labels = labels or {}
        self.transactions, self.in_transaction = 0, 0
        # A statement outside transaction() opens one that stays open until commit(): a
        # transaction() then would only be a savepoint inside it, committed at the very end.
        self.left_open, self.savepoints = False, 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.left_open = self.left_open or not self.in_transaction
        self.statements.append((sql, params, self.in_transaction))
        if isinstance(sql, main.sql.Composed):  # the only one: run_day naming the live column
            self.labels["embedding"] = main.LABEL
        return self

    def fetchone(self):
        sql, params, _ = self.statements[-1]
        if sql == main.EMPTY:
            return (True,)  # a new database: no chunks yet
        if sql == main.CHUNKS_EXIST:
            return (False,)  # nor a chunks table
        return (self.labels.get(params[1]),) if sql == main.COLUMN_LABEL else None

    def fetchall(self):
        sql, _, _ = self.statements[-1]
        if sql == main.COLUMN_TYPES:  # a database made by SCHEMA: nothing to upgrade
            return [("embedding", "halfvec"), ("vote_passage", "bool")]
        return []

    def executemany(self, sql, rows):
        if self.refused and any(self.refused in row[:2] for row in rows):  # an item_id
            raise psycopg.errors.UniqueViolation("duplicate key")  # as for the same chunk twice
        self.statements.append((sql, rows, self.in_transaction))

    def commit(self):
        self.left_open = False

    @contextlib.contextmanager
    def transaction(self):
        self.savepoints += self.left_open
        self.transactions += 1
        self.in_transaction = self.transactions
        try:
            yield
        finally:
            self.in_transaction = 0

    @contextlib.contextmanager
    def cursor(self):
        yield self  # the cursor's statements go to the same list


class FakeDatabase(list):
    """The connections run_day opened. Once refuse(item_id) is called, the database refuses
    the rows of that item."""

    refused = None

    def refuse(self, item_id: str) -> None:
        self.refused = item_id


def fake_embed(chunks):
    """Each vector holds its chunk's ord; each call's chunk ids go to fake_embed.calls."""
    fake_embed.calls.append([c.chunk_id for c in chunks])
    return [np.full(2, c.ord, dtype=np.float32) for c in chunks]


@pytest.fixture
def fake_db(data_dir, monkeypatch) -> FakeDatabase:
    """A fake database, and chunks embedded on this machine by fake_embed."""
    password_file = data_dir / "postgres_password"
    password_file.write_text("secret\n")
    monkeypatch.setattr(main, "PASSWORD_FILE", str(password_file))
    database = FakeDatabase()

    def connect(url, password):
        database.append(FakeConnection(password, database.refused))
        return database[-1]

    monkeypatch.setattr(main.psycopg, "connect", connect)
    monkeypatch.setattr(main, "register_vector", lambda conn: None)
    monkeypatch.setattr(main, "EMBED_URL", "")  # no embed service: embedded on this machine
    monkeypatch.setattr(main, "embed", fake_embed)
    fake_embed.calls = []
    return database


def saved_manifest(data_dir) -> dict:
    (path,) = (data_dir / "manifests" / "index").glob("*.json")
    return json.loads(path.read_text())


def test_a_day_is_replaced_in_one_transaction_with_its_figures_and_a_manifest(
    arxiv_day, fake_db, data_dir
):
    assert main.run_day(DAY) == []

    (conn,) = fake_db
    assert conn.password == "secret"  # read from the file, without its newline
    (timeout, chunks_exist, schema, timeout_again, label, empty, name_label, not_plain,
     old_columns, lock, live, delete, items, chunks, vote_passages, item_vectors,
     figures) = conn.statements  # fmt: skip
    assert chunks_exist[0] == main.CHUNKS_EXIST  # a new database: no chunks to lock first
    # The schema step, then the model's check and the upgrade, each giving up on a lock in 5 s.
    assert timeout[0] == timeout_again[0] == "SET LOCAL lock_timeout = '5s'"
    assert schema == (main.SCHEMA, None, 0)
    # A new database: the first day names the live vectors' model, index's own.
    assert label == (main.COLUMN_LABEL, ("chunks", "embedding"), 0) and empty[0] == main.EMPTY
    assert isinstance(name_label[0], main.sql.Composed)
    # Then looks for vector columns not kept in the row, and a layout to upgrade: none here.
    assert (not_plain, old_columns) == ((main.NOT_PLAIN, None, 0), (main.COLUMN_TYPES, None, 0))
    # The rest in one transaction: readers see the old day or the new one, never half of it.
    # It locks chunks, then checks the live model again (a --switch meanwhile: test_reembed_sql).
    assert lock[0] == "LOCK TABLE chunks IN ROW EXCLUSIVE MODE" and live[:2] == label[:2]
    assert {number for _, _, number in (lock, live, delete, items, chunks, vote_passages,
                                        item_vectors, figures)} == {1}  # fmt: skip
    # A re-run replaces arXiv's day, and any of its papers loaded under another day.
    assert delete[1] == (DAY, "arxiv", ["arxiv:2610.13672", "arxiv:2610.13673"])
    assert [row[0] for row in items[1]] == ["arxiv:2610.13672", "arxiv:2610.13673"]
    assert [row[8] for row in items[1]] == [["cs.CL"], ["cs.CL"]]  # categories, for filters
    # Each chunk with what was embedded before its text, and its own vector.
    assert [(row[0], row[5], float(row[6][0])) for row in chunks[1]] == [
        (chunk(n).chunk_id, "A title > Intro", n) for n in range(3)
    ]
    # Then each paper's vote passage is marked, and its item vector computed, under the live model.
    assert vote_passages[:2] == (main.VOTE_PASSAGES, {"items": [
        "arxiv:2610.13672", "arxiv:2610.13673"]})  # fmt: skip
    assert item_vectors[:2] == (main.ITEM_VECTORS, {"model": main.LABEL, "items": [
        "arxiv:2610.13672", "arxiv:2610.13673"]})  # fmt: skip
    # Only the figure with a URL: the page can't show the other one yet.
    assert [row[0] for row in figures[1]] == ["arxiv:2610.13672#fig1"]

    manifest = saved_manifest(data_dir)
    assert {row[-1] for row in items[1] + chunks[1] + figures[1]} == {manifest["run_id"]}
    assert [i["path"] for i in manifest["inputs"]] == [
        "normalized/items/arxiv/2026-10-09.jsonl",
        "derived/chunks/arxiv/2026-10-09.jsonl",
        "derived/figures/arxiv/2026-10-09.jsonl",
    ]
    # The chunks' vectors, kept in the bucket, then the rows.
    assert manifest["outputs"][0]["path"] == "derived/vectors/arxiv/2026-10-09.npz"
    assert manifest["outputs"][1:] == [{"table": "items", "records": 2},
                                       {"table": "chunks", "records": 3},
                                       {"table": "figures", "records": 1}]  # fmt: skip
    assert manifest["params"]["embedder"] == {"device": "cpu"}
    assert manifest["params"]["dtype"] == "float32"
    assert manifest["params"]["items_by_source"] == {"arxiv": 2}


def test_a_day_embedded_by_the_embed_service_records_which_one_in_its_manifest(
    arxiv_day, fake_db, data_dir, monkeypatch
):
    monkeypatch.setattr(main, "EMBED_URL", "https://embed.test")
    monkeypatch.setattr(main, "embed_remote",
                        lambda chunks, client: ([np.zeros(2, dtype=np.float32)] * len(chunks),
                                                HEALTH))  # fmt: skip
    main.run_day(DAY)

    params = saved_manifest(data_dir)["params"]
    assert params["embedder"] == {"url": "https://embed.test", "device": "cuda",
                                  "gpu": "NVIDIA L4", "code_version": "927c0c0"}  # fmt: skip
    assert params["dtype"] == "bfloat16"


def test_every_source_of_items_is_loaded_in_its_own_transaction(three_sources, fake_db, data_dir):
    assert main.run_day(DAY) == []

    (conn,) = fake_db
    deletes = [(params[:2], number) for sql, params, number in conn.statements
               if str(sql).startswith("DELETE")]  # fmt: skip
    # Each source replaces its own day. hn has posts only: nothing of it is loaded here.
    assert deletes == [((DAY, "arxiv"), 1), ((DAY, "hn"), 2), ((DAY, "labnews"), 3)]
    assert conn.savepoints == 0  # each one its own transaction, committed when it ends
    rows = {sql.split()[2]: rows for sql, rows, number in conn.statements if number == 3}
    (announcement,) = rows["items"]
    # No paper fields for an announcement: no categories, empty details.
    assert announcement[:4] == (NEWS, DAY, "labnews", "announcement")
    assert announcement[8] == [] and announcement[9].obj == {}
    assert [row[0] for row in rows["chunks"]] == [f"{NEWS}#c0000", f"{NEWS}#c0001"]
    assert rows["figures"] == []  # its figures file is empty
    # Each source's chunks embedded on their own; none for hn.
    assert fake_embed.calls == [[chunk(n).chunk_id for n in range(3)],
                                [f"{NEWS}#c0000", f"{NEWS}#c0001"]]  # fmt: skip

    manifest = saved_manifest(data_dir)
    assert manifest["params"]["items_by_source"] == {"arxiv": 2, "labnews": 1}
    assert manifest["params"]["failed"] == []
    assert [o["path"] for o in manifest["outputs"][:2]] == [
        "derived/vectors/arxiv/2026-10-09.npz",
        "derived/vectors/labnews/2026-10-09.npz",
    ]
    assert manifest["outputs"][2:] == [{"table": "items", "records": 3},
                                       {"table": "chunks", "records": 5},
                                       {"table": "figures", "records": 1}]  # fmt: skip
    assert [i["path"] for i in manifest["inputs"]][3:] == [
        "normalized/items/hn/2026-10-09.jsonl",
        "normalized/items/labnews/2026-10-09.jsonl",
        "derived/chunks/labnews/2026-10-09.jsonl",
        "derived/figures/labnews/2026-10-09.jsonl",
    ]


def replaced(database: FakeDatabase) -> list[str]:
    """The sources whose day was replaced, in order."""
    (conn,) = database
    # str(): the statement naming the live model is a psycopg sql.Composed.
    return [params[1] for sql, params, _ in conn.statements if str(sql).startswith("DELETE")]


def test_a_chunk_whose_item_is_missing_fails_its_source_before_it_is_embedded(
    three_sources, fake_db, data_dir
):
    write_news([item(NEWS, "announcement")], [chunk(0, NEWS), chunk(0, "labnews:another")])
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]  # labnews's old rows stay
    assert len(fake_embed.calls) == 1  # arXiv's only
    assert saved_manifest(data_dir)["params"]["failed"] == ["labnews"]


def test_a_figure_with_no_number_fails_its_source_only(three_sources, fake_db):
    bad = Figure(figure_id=f"{NEWS}#figure-a", item_id=NEWS, caption=None, url="https://a.png",
                 run_id="x")  # fmt: skip
    write_jsonl(paths.figures_file("labnews", DAY), [bad])
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]


def test_a_figure_named_after_no_item_fails_its_source_only(three_sources, fake_db):
    # Two sources writing figure "7" would block each other on every run.
    figure = Figure(figure_id="7", item_id=NEWS, caption=None, url="https://a.png", run_id="x")
    write_jsonl(paths.figures_file("labnews", DAY), [figure])
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]


def test_a_chunk_named_after_another_item_fails_its_source_only(three_sources, fake_db):
    # Its id would replace arXiv's chunk of that name, and arXiv would then fail on every run.
    write_news([item(NEWS, "announcement")], [chunk(0, NEWS).model_copy(
        update={"chunk_id": "arxiv:2610.13672#c0000"})])  # fmt: skip
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]


def test_a_day_no_source_wrote_stops_the_run(fake_db):
    with pytest.raises(ValueError, match="no source wrote items for 2026-10-09"):
        main.run_day(DAY)
    assert fake_db == []  # the database is left alone


def test_a_record_that_does_not_fit_fails_its_source_only(three_sources, fake_db):
    paths.items_file("labnews", DAY).write_text('{"not": "an item"}\n')
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]


def test_items_filed_under_another_source_are_refused(three_sources, fake_db):
    cases = [item("arxiv:2610.99999", "announcement"),  # another source's id and source
             item("labnews:a", "announcement", source="arxiv"),  # another source's source
             item("other:a", "announcement", source="labnews")]  # another source's id only  # fmt: skip
    for case in cases:
        write_news([case], [])
        assert main.run_day(DAY) == ["labnews"]
    assert [replaced([conn]) for conn in fake_db] == [["arxiv", "hn"]] * 3


def test_rows_the_database_refuses_fail_their_source_only(three_sources, fake_db, data_dir):
    fake_db.refuse(NEWS)
    assert main.run_day(DAY) == ["labnews"]
    manifest = saved_manifest(data_dir)
    assert manifest["params"]["items_by_source"] == {"arxiv": 2}
    assert next(o for o in manifest["outputs"] if "table" in o) == {"table": "items", "records": 2}


@pytest.mark.parametrize("missing", ["chunks", "figures"])
def test_a_source_missing_its_chunks_or_figures_file_keeps_its_rows(three_sources, fake_db,
                                                                    missing):  # fmt: skip
    # Loading it would empty its day's search: a day left in the old layout, a step that failed.
    getattr(paths, f"{missing}_file")("arxiv", DAY).unlink()
    assert main.run_day(DAY) == ["arxiv"]
    assert replaced(fake_db) == ["hn", "labnews"]


@pytest.mark.parametrize("old_layout", [True, False])
def test_a_missing_file_says_how_to_fix_it_without_emptying_the_day(arxiv_day, old_layout):
    from rumi_common.manifest import Run

    new = paths.chunks_file("arxiv", DAY)
    if old_layout:  # a day processed before chunks were filed by source
        new.rename(new.parent.parent / new.name)
    else:  # process_papers stopped before writing it
        new.unlink()
    hint = "old layout: move it under arxiv/" if old_layout else "process_papers for arXiv"
    with pytest.raises(ValueError, match=hint) as error:
        main.read_source("arxiv", DAY, Run("index", {}))
    assert "empty" not in str(error.value)  # an empty file would wipe the day's chunks


def test_a_source_with_no_chunks_loads_its_items_without_calling_embed(three_sources, fake_db):
    write_news([item(NEWS, "announcement")], [])
    assert main.run_day(DAY) == []
    (conn,) = fake_db
    rows = {sql.split()[2]: rows for sql, rows, number in conn.statements if number == 3}
    assert [row[0] for row in rows["items"]] == [NEWS] and rows["chunks"] == []
    assert len(fake_embed.calls) == 1  # arXiv's only: nothing to embed for labnews


def test_a_missing_paper_source_fails_while_the_others_load(fake_db):
    # The papers are the app's main path: arXiv's file missing is an error, even if another
    # source wrote the day.
    write_news([item(NEWS, "announcement")], [chunk(0, NEWS)])
    assert main.run_day(DAY) == ["arxiv"]
    assert replaced(fake_db) == ["labnews"]


def test_a_missing_vector_fails_its_source_only(three_sources, fake_db, monkeypatch, caplog):
    monkeypatch.setattr(
        main,
        "embed",
        lambda chunks: fake_embed(chunks)[: 1 if NEWS in chunks[0].chunk_id else None],
    )
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]
    assert "embedding returned 1 vectors for 2 chunks" in caplog.text


def test_embed_failing_leaves_out_the_sources_with_chunks_only(three_sources, fake_db, data_dir,
                                                               monkeypatch):  # fmt: skip
    def embed_down(chunks):
        fake_embed.calls.append([c.chunk_id for c in chunks])
        raise RuntimeError("embed /health failed 3 times")

    monkeypatch.setattr(main, "embed", embed_down)
    # hn has nothing to embed: it still runs, and isn't reported. labnews isn't tried.
    assert main.run_day(DAY) == ["arxiv", "labnews"]
    assert replaced(fake_db) == ["hn"]
    assert len(fake_embed.calls) == 1
    assert saved_manifest(data_dir)["params"]["failed"] == ["arxiv", "labnews"]


def test_the_run_exits_with_an_error_when_a_source_is_not_loaded(monkeypatch):
    monkeypatch.setenv("RUMI_DAY", "2026-10-09")
    monkeypatch.setattr(main, "run_day", lambda day: [])
    main.main()  # every source loaded: exit code 0
    monkeypatch.setattr(main, "run_day", lambda day: ["labnews"])
    with pytest.raises(SystemExit, match="not loaded: labnews"):
        main.main()


def test_the_flags_run_reembed_or_switch_instead_of_the_day(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "run_day", lambda day: calls.append("day") or [])
    monkeypatch.setattr(main, "reembed", lambda: calls.append("reembed"))
    monkeypatch.setattr(main, "switch", lambda: calls.append("switch"))
    monkeypatch.setattr(main, "upgrade_only", lambda: calls.append("upgrade"))
    main.main(["--reembed"])
    main.main(["--switch"])
    main.main(["--upgrade"])
    assert calls == ["reembed", "switch", "upgrade"]  # no RUMI_DAY needed


def test_a_day_is_not_indexed_into_another_models_vectors():
    # After a switch to a fine-tuned model, an index still set to base must stop, not mix them.
    conn = FakeConnection("secret", labels={"embedding": "rumi-embedder@20261126-v3"})
    with pytest.raises(RuntimeError, match="come from rumi-embedder@20261126-v3"):
        main.check_live_model(conn)
    conn = FakeConnection("secret", labels={"embedding": main.LABEL})
    main.check_live_model(conn)
    assert len(conn.statements) == 1  # read, nothing written


def test_a_chunk_stores_what_was_embedded_before_its_text_not_a_second_copy():
    assert main.prefix(chunk(0)) == "A title > Intro"  # "A title > Intro\ntext 0"
    assert main.prefix(chunk(0).model_copy(update={"text_for_embedding": "text 0"})) is None
    with pytest.raises(ValueError, match="not <prefix>"):
        main.prefix(chunk(0).model_copy(update={"text_for_embedding": "A title\nother text"}))


def test_a_chunk_whose_embedded_text_is_not_prefix_and_text_fails_before_embedding(
    three_sources, fake_db, data_dir
):
    other = chunk(0, NEWS).model_copy(update={"text_for_embedding": "the text, rewritten"})
    write_news([item(NEWS, "announcement")], [other])
    assert main.run_day(DAY) == ["labnews"]
    assert replaced(fake_db) == ["arxiv", "hn"]  # labnews keeps its old rows
    assert fake_embed.calls == [[chunk(n).chunk_id for n in range(3)]]  # labnews not embedded


def test_a_day_loaded_again_reads_its_vectors_back_instead_of_embedding(
    arxiv_day, fake_db, data_dir
):
    main.run_day(DAY)
    saved = np.load(data_dir / "derived/vectors/arxiv/2026-10-09.npz")
    assert (str(saved["model"]), saved["vectors"].dtype, saved["vectors"].shape) == (
        main.LABEL,
        np.float16,
        (3, 2),
    )
    fake_embed.calls = []
    main.run_day(DAY)  # the same day again
    assert fake_embed.calls == []  # nothing embedded
    (*_, conn) = fake_db
    (chunks,) = [
        rows for sql, rows, _ in conn.statements if str(sql).startswith("INSERT INTO chunks")
    ]
    assert [float(row[6][0]) for row in chunks] == [0, 1, 2]  # the saved vectors
    assert saved_manifest_with(data_dir, "inputs", "derived/vectors/arxiv/2026-10-09.npz")


def saved_manifest_with(data_dir, key: str, path: str) -> bool:
    """Whether one of the manifests lists this file in its inputs or outputs."""
    for file in (data_dir / "manifests" / "index").glob("*.json"):
        if path in [entry.get("path") for entry in json.loads(file.read_text())[key]]:
            return True
    return False


@pytest.mark.parametrize("change", ["model", "texts"])
def test_vectors_saved_for_other_texts_or_another_model_are_not_used(
    arxiv_day, fake_db, data_dir, monkeypatch, change
):
    main.run_day(DAY)
    if change == "model":
        monkeypatch.setattr(main, "LABEL", "rumi-embedder@other")
        monkeypatch.setattr(main, "check_live_model", lambda conn: None)
    else:
        write_jsonl(paths.chunks_file("arxiv", DAY),
                    [chunk(n).model_copy(update={"text": f"new {n}", "text_for_embedding":
                                                 f"A title > Intro\nnew {n}"}) for n in range(3)])  # fmt: skip
    fake_embed.calls = []
    main.run_day(DAY)
    assert len(fake_embed.calls) == 1  # embedded again, and saved for the new ones
    saved = np.load(data_dir / "derived/vectors/arxiv/2026-10-09.npz")
    assert str(saved["texts"]) == main.texts_digest(
        main.read_source("arxiv", DAY, main.Run("index", params={}))[1]
    )


def test_saved_vectors_let_a_source_load_while_embed_is_down(three_sources, fake_db, data_dir,
                                                            monkeypatch):  # fmt: skip
    main.run_day(DAY)  # both sources' vectors saved
    (data_dir / "derived/vectors/arxiv/2026-10-09.npz").unlink()

    def down(chunks):
        raise RuntimeError("embed unreachable")

    monkeypatch.setattr(main, "embed", down)
    assert main.run_day(DAY) == ["arxiv"]  # labnews loads from its file
    assert replaced(fake_db[-1:]) == ["hn", "labnews"]


def test_the_prune_flag_prunes(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "prune", lambda: calls.append("prune"))
    main.main(["--prune"])
    assert calls == ["prune"]


def test_an_unreadable_vectors_file_is_embedded_again_and_written_anew(
    arxiv_day, fake_db, data_dir
):
    file = data_dir / "derived/vectors/arxiv/2026-10-09.npz"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"cut short")
    assert main.run_day(DAY) == []
    assert fake_embed.calls == [[chunk(n).chunk_id for n in range(3)]]
    assert str(np.load(file)["model"]) == main.LABEL


def test_a_vectors_file_that_cannot_be_written_does_not_stop_the_load(arxiv_day, fake_db, data_dir,
                                                                       caplog):  # fmt: skip
    (data_dir / "derived").mkdir(parents=True, exist_ok=True)
    (data_dir / "derived" / "vectors").write_text("a file where the folder goes")
    assert main.run_day(DAY) == []  # loaded all the same
    assert "not written" in caplog.text
    assert [o["table"] for o in saved_manifest(data_dir)["outputs"]] == [
        "items",
        "chunks",
        "figures",
    ]
