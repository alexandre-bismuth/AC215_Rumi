import json
from datetime import UTC, date, datetime

import httpx
import main
import pytest
from rumi_common.schemas import Chunk, Item, PaperDetails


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

    with pytest.raises(RuntimeError, match="serves"):
        main.embed_remote([chunk(0)], embed_client(handler))
