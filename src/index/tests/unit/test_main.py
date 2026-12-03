import contextlib
import json
from datetime import UTC, date, datetime

import google.oauth2.credentials
import httpx
import main
import numpy as np
import pytest
from rumi_common import paths
from rumi_common.jsonl import write_jsonl
from rumi_common.schemas import Chunk, Figure, Item, PaperDetails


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


def chunk(n: int) -> Chunk:
    return Chunk(
        chunk_id=f"arxiv:2610.13672#c{n:04d}",
        item_id="arxiv:2610.13672",
        ord=n,
        section_path=["Intro"],
        text=f"text {n}",
        text_for_embedding=f"A title > Intro\ntext {n}",
        n_tokens=3,
        run_id="process_papers-20261013T000000Z",
    )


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

DAY = date(2026, 10, 9)


def paper(item_id: str) -> Item:
    return Item(item_id=item_id, kind="paper", source="arxiv", title="A title",
                text="An abstract", url=f"https://arxiv.org/abs/{item_id.removeprefix('arxiv:')}",
                published_at=datetime(2026, 10, 9, tzinfo=UTC),
                ingested_at=datetime(2026, 10, 13, tzinfo=UTC),
                run_id="ingest_papers-20261013T000000Z")  # fmt: skip


class FakeConnection:
    """The parts of a psycopg connection run_day uses. Records each statement with its
    parameters (or rows), and whether it ran inside the transaction. Answers the query for a
    column's model from `labels`."""

    def __init__(self, password: str, labels: dict | None = None):
        self.password, self.statements, self.in_transaction = password, [], False
        self.labels = labels or {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.statements.append((sql, params, self.in_transaction))
        return self

    def fetchone(self):
        sql, params, _ = self.statements[-1]
        return (self.labels.get(params[0]),) if sql == main.COLUMN_LABEL else None

    def executemany(self, sql, rows):
        self.statements.append((sql, rows, self.in_transaction))

    def commit(self):
        pass

    @contextlib.contextmanager
    def transaction(self):
        self.in_transaction = True
        yield
        self.in_transaction = False

    @contextlib.contextmanager
    def cursor(self):
        yield self  # the cursor's statements go to the same list


@pytest.fixture
def day_on_disk(tmp_path, monkeypatch) -> list[FakeConnection]:
    """2 papers, 3 chunks and 2 figures (one with a URL) for DAY, and a fake database."""
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    write_jsonl(paths.items_file("arxiv", DAY), [paper("arxiv:2610.13672"),
                                                 paper("arxiv:2610.13673")])  # fmt: skip
    write_jsonl(paths.chunks_file(DAY), [chunk(n) for n in range(3)])
    write_jsonl(paths.figures_file(DAY), [
        Figure(figure_id="arxiv:2610.13672#fig1", item_id="arxiv:2610.13672", caption="Figure 1.",
               url="https://arxiv.org/html/2610.13672v1/x1.png", run_id="process_papers-x"),
        Figure(figure_id="arxiv:2610.13672#fig2", item_id="arxiv:2610.13672", caption="Figure 2.",
               path="derived/figures/arxiv/2610.13672/fig2.svg", run_id="process_papers-x"),
    ])  # fmt: skip
    password_file = tmp_path / "postgres_password"
    password_file.write_text("secret\n")
    monkeypatch.setattr(main, "PASSWORD_FILE", str(password_file))
    connections = []

    def connect(url, password):
        connections.append(FakeConnection(password))
        return connections[-1]

    monkeypatch.setattr(main.psycopg, "connect", connect)
    monkeypatch.setattr(main, "register_vector", lambda conn: None)
    return connections


def saved_manifest(data_dir) -> dict:
    (path,) = (data_dir / "manifests" / "index").glob("*.json")
    return json.loads(path.read_text())


def test_a_day_is_replaced_in_one_transaction_with_its_figures_and_a_manifest(
    day_on_disk, tmp_path, monkeypatch
):
    monkeypatch.setattr(main, "EMBED_URL", "")  # no embed service: embedded on this machine
    monkeypatch.setattr(main, "embed",
                        lambda chunks: [np.full(2, c.ord, dtype=np.float32) for c in chunks])  # fmt: skip
    main.run_day(DAY)

    (conn,) = day_on_disk
    assert conn.password == "secret"  # read from the file, without its newline
    schema, label, name_label, delete, items, chunks, figures = conn.statements
    assert schema == (main.SCHEMA, None, False)
    # A new database: the first day names the live vectors' model.
    assert label == (main.COLUMN_LABEL, ("embedding",), False)
    assert isinstance(name_label[0], main.sql.Composed)
    # The rest in one transaction: readers see the old day or the new one, never half of it.
    assert all(inside for _, _, inside in (delete, items, chunks, figures))
    # A re-run replaces the day, and any of its papers loaded under another day.
    assert delete[1] == (DAY, ["arxiv:2610.13672", "arxiv:2610.13673"])
    assert [row[0] for row in items[1]] == ["arxiv:2610.13672", "arxiv:2610.13673"]
    # Each chunk with its own vector.
    assert [(row[0], float(row[6][0])) for row in chunks[1]] == [
        (chunk(n).chunk_id, n) for n in range(3)
    ]
    # Only the figure with a URL: the page can't show the other one yet.
    assert [row[0] for row in figures[1]] == ["arxiv:2610.13672#fig1"]

    manifest = saved_manifest(tmp_path)
    assert {row[-1] for row in items[1] + chunks[1] + figures[1]} == {manifest["run_id"]}
    assert [i["path"] for i in manifest["inputs"]] == [
        "normalized/items/arxiv/2026-10-09.jsonl",
        "derived/chunks/2026-10-09.jsonl",
        "derived/figures/2026-10-09.jsonl",
    ]
    assert manifest["outputs"] == [{"table": "items", "records": 2},
                                   {"table": "chunks", "records": 3},
                                   {"table": "figures", "records": 1}]  # fmt: skip
    assert manifest["params"]["embedder"] == {"device": "cpu"}
    assert manifest["params"]["dtype"] == "float32"


def test_a_day_embedded_by_the_embed_service_records_which_one_in_its_manifest(
    day_on_disk, tmp_path, monkeypatch
):
    monkeypatch.setattr(main, "EMBED_URL", "https://embed.test")
    monkeypatch.setattr(main, "embed_remote",
                        lambda chunks, client: ([np.zeros(2, dtype=np.float32)] * len(chunks),
                                                HEALTH))  # fmt: skip
    main.run_day(DAY)

    params = saved_manifest(tmp_path)["params"]
    assert params["embedder"] == {"url": "https://embed.test", "device": "cuda",
                                  "gpu": "NVIDIA L4", "code_version": "927c0c0"}  # fmt: skip
    assert params["dtype"] == "bfloat16"


def test_a_day_is_not_indexed_into_another_models_vectors():
    # After a switch to a fine-tuned model, an index still set to base must stop, not mix them.
    conn = FakeConnection("secret", labels={"embedding": "rumi-embedder@20261126-v3"})
    with pytest.raises(RuntimeError, match="come from rumi-embedder@20261126-v3"):
        main.check_live_model(conn)
    conn = FakeConnection("secret", labels={"embedding": main.LABEL})
    main.check_live_model(conn)
    assert len(conn.statements) == 1  # read, nothing written
