import json
import zlib

import feedback_eval
import httpx
import numpy as np
import pytest


def row(user, item, label, rated_at, title=None):
    return {
        "profile_id": user,
        "profile_text": f"profile {user}",
        "item_id": item,
        "title": title or f"title {item}",
        "abstract": "abstract",
        "label": label,
        "rated_at": rated_at,
    }


def test_feedback_is_the_first_ratings_and_is_never_ranked():
    rows = [
        row("u", "arxiv:4", 0, "2024-09-04"),
        row("u", "arxiv:1", 1, "2024-09-01"),
        row("u", "arxiv:3", 1, "2024-09-03"),
        row("u", "arxiv:2", 0, "2024-09-02"),
        row("u", "arxiv:5", 1, "2024-09-05"),
    ]
    users, dropped = feedback_eval.split_feedback(rows, 2)
    assert dropped == 0
    [user] = users
    assert user["liked_titles"] == ["title arxiv:1"]  # rated first
    assert user["disliked"] == ["title arxiv:2\nabstract"]
    assert user["papers"] == ["title arxiv:3\nabstract", "title arxiv:4\nabstract",
                              "title arxiv:5\nabstract"]  # fmt: skip
    assert user["labels"] == [1, 0, 1]


def test_same_time_ratings_are_ordered_by_item_id():
    rows = [row("u", "arxiv:b", 1, "2024-09-01"), row("u", "arxiv:a", 0, "2024-09-01")]
    rows += [row("u", "arxiv:c", 1, "2024-09-02"), row("u", "arxiv:d", 0, "2024-09-03")]
    [user], _ = feedback_eval.split_feedback(rows, 1)
    assert user["disliked"] == ["title arxiv:a\nabstract"]  # a before b
    assert user["labels"] == [1, 1, 0]


def test_users_need_a_liked_and_a_disliked_paper_after_the_feedback():
    rows = [row("u", "arxiv:1", 0, "2024-09-01")]  # the only 👎 is in the feedback
    rows += [row("u", "arxiv:2", 1, "2024-09-02"), row("u", "arxiv:3", 1, "2024-09-03")]
    rows += [row("v", "arxiv:1", 1, "2024-09-01")]  # nothing left to rank
    users, dropped = feedback_eval.split_feedback(rows, 1)
    assert users == [] and dropped == 2


def test_with_titles():
    assert feedback_eval.with_titles("I study X.", []) == "I study X."
    text = feedback_eval.with_titles("I study X.", ["A", "B"])
    assert text == "I study X.\n\nPapers I liked recently:\nA\nB"


def test_feedback_vector_moves_toward_liked_and_away_from_disliked():
    profile = np.array([1.0, 0.0, 0.0])
    liked = np.array([[0.0, 1.0, 0.0], [0.0, 1.0, 0.0]])
    disliked = np.array([[0.0, 0.0, 1.0]])
    moved = feedback_eval.feedback_vector(profile, liked, disliked, alpha=1.0, beta=1.0)
    assert moved == pytest.approx(np.array([1.0, 1.0, -1.0]) / np.sqrt(3))
    assert np.linalg.norm(moved) == pytest.approx(1.0)
    # No feedback: the profile itself, and the profile isn't changed in place.
    empty = np.empty((0, 3))
    assert feedback_eval.feedback_vector(profile, empty, empty, 1.0, 1.0) == pytest.approx(profile)
    assert profile == pytest.approx(np.array([1.0, 0.0, 0.0]))


def test_compare_gives_each_ranking_its_gain_over_the_profile():
    users = [{"labels": [1, 0]}, {"labels": [0, 1]}]
    scores = {"profile": [[0, 1], [1, 0]], "better": [[1, 0], [0, 1]]}  # profile is always wrong
    metrics = feedback_eval.compare(users, scores, bootstrap=50, rng=np.random.default_rng(0))
    at5 = metrics["ndcg@5"]
    assert at5["better"]["mean"] == 1.0
    assert at5["profile"]["mean"] == pytest.approx(1 / np.log2(3), abs=1e-4)
    assert at5["better"]["minus_profile"]["mean"] == pytest.approx(1 - 1 / np.log2(3), abs=1e-4)
    assert "minus_profile" not in at5["profile"] and "minus_profile" not in at5["random"]


def fake_vector(text: str) -> list[float]:
    """A unit vector per text, the same every time: topic words decide most of it."""
    vector = np.zeros(8)
    vector[0] = 3.0 if "graphs" in text else 0.0
    vector[1] = 3.0 if "speech" in text else 0.0
    vector[2 + zlib.crc32(text.encode()) % 6] = 1.0
    return (vector / np.linalg.norm(vector)).tolist()


def fake_embed_service(requests: list):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "device": "cpu"})
        body = json.loads(request.content)
        requests.append(body)
        return httpx.Response(200, json={"vectors": [fake_vector(t) for t in body["texts"]]})

    return httpx.MockTransport(handle)


def test_embed_sends_batches_and_kinds(monkeypatch):
    monkeypatch.setattr(feedback_eval, "EMBED_BATCH", 2)
    requests = []
    with httpx.Client(base_url="http://embed", transport=fake_embed_service(requests)) as client:
        vectors = feedback_eval.embed(client, ["a", "b", "c"], "profile")
    assert vectors.shape == (3, 8)
    assert [len(r["texts"]) for r in requests] == [2, 1]
    assert {r["kind"] for r in requests} == {"profile"}


def write_snapshot(folder):
    """Two users who like papers on one topic: speech for u, graphs for v. Their profiles say
    nothing about it, so only the feedback can find it."""
    rows = []
    for user, topic, other in (("u", "speech", "graphs"), ("v", "graphs", "speech")):
        for day in range(1, 9):
            liked = day % 2 == 1
            title = f"{topic if liked else other} paper {user}{day}"
            rows.append(row(user, f"arxiv:{user}{day}", int(liked), f"2024-09-0{day}", title))
    (folder / "val.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")


def test_run_ranks_with_the_feedback(tmp_path):
    write_snapshot(tmp_path)
    args = feedback_eval.parse_args(
        ["--data", str(tmp_path), "--out", "x.json", "--feedback", "4", "--alpha", "1",
         "--beta", "0", "0.5", "--bootstrap", "20"]
    )  # fmt: skip
    requests = []
    with httpx.Client(base_url="http://embed", transport=fake_embed_service(requests)) as client:
        results = feedback_eval.run(args, client)
    size = results["sizes"]["4"]
    assert size["users"] == 2 and size["median_ranked"] == 4.0
    at5 = size["metrics"]["ndcg@5"]
    assert set(at5) == {"random", "profile", "titles", "vector_a1_b0", "vector_a1_b0.5"}
    assert at5["vector_a1_b0.5"]["mean"] == 1.0  # the 👍 topic comes first for both users
    assert results["best_gain_at5"]["feedback"] == 4
    # Papers as documents, profiles (alone, then with titles) with the instruction.
    assert [r["kind"] for r in requests] == ["document", "profile", "profile"]


def test_run_skips_sizes_that_leave_nobody(tmp_path):
    write_snapshot(tmp_path)
    args = feedback_eval.parse_args(["--data", str(tmp_path), "--out", "x", "--feedback", "8"])
    with httpx.Client(base_url="http://embed", transport=fake_embed_service([])) as client:
        results = feedback_eval.run(args, client)
    assert results == {"sizes": {}, "best_gain_at5": None}


def test_run_stops_on_an_empty_split(tmp_path):
    args = feedback_eval.parse_args(["--data", str(tmp_path), "--out", "x"])
    with pytest.raises(SystemExit, match="no rows"):
        feedback_eval.run(args, httpx.Client())


def test_main_writes_the_results(tmp_path, monkeypatch):
    write_snapshot(tmp_path)
    out = tmp_path / "out" / "feedback-val.json"
    argv = ["feedback_eval.py", "--data", str(tmp_path), "--out", str(out), "--feedback", "4",
            "--embed-url", "http://embed", "--bootstrap", "20"]  # fmt: skip
    monkeypatch.setattr("sys.argv", argv)
    monkeypatch.setattr(feedback_eval, "identity_token", lambda url: "token")
    transport = fake_embed_service([])
    real_client = httpx.Client
    monkeypatch.setattr(
        feedback_eval.httpx, "Client", lambda **kwargs: real_client(transport=transport, **kwargs)
    )
    feedback_eval.main()
    result = json.loads(out.read_text())
    assert result["split"] == "val" and result["embed"]["device"] == "cpu"
    assert result["best_gain_at5"]["feedback"] == 4


class FakeUserCredentials(feedback_eval.google.oauth2.credentials.Credentials):
    def __init__(self):
        super().__init__(token=None)

    def refresh(self, request):
        self._id_token = "user-id-token"

    @property
    def id_token(self):
        return self._id_token


def test_identity_token_from_a_teammate_login(monkeypatch):
    monkeypatch.setattr(feedback_eval.google.auth, "default", lambda: (FakeUserCredentials(), "p"))
    assert feedback_eval.identity_token("https://embed") == "user-id-token"


def test_identity_token_from_a_service_account(monkeypatch):
    monkeypatch.setattr(feedback_eval.google.auth, "default", lambda: (object(), "p"))
    monkeypatch.setattr(
        feedback_eval.id_token, "fetch_id_token", lambda request, audience: f"sa:{audience}"
    )
    assert feedback_eval.identity_token("https://embed") == "sa:https://embed"


def test_next_day_ranks_only_papers_rated_after_the_last_vote_day():
    rows = [
        row("u", "arxiv:1", 1, "2024-09-01T10:00"),
        row("u", "arxiv:2", 0, "2024-09-01T10:05"),  # same sitting as the vote
        row("u", "arxiv:3", 1, "2024-09-01T10:06"),
        row("u", "arxiv:4", 0, "2024-09-02T09:00"),
        row("u", "arxiv:5", 1, "2024-09-03T09:00"),
    ]
    [user], _ = feedback_eval.split_feedback(rows, 1, next_day=True)
    assert user["labels"] == [0, 1]  # arxiv:4 and arxiv:5
    [user], _ = feedback_eval.split_feedback(rows, 1)
    assert user["labels"] == [0, 1, 0, 1]
