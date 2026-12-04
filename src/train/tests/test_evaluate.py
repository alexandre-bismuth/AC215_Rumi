import json
import math

import evaluate
import numpy as np
import pytest


def test_ndcg_perfect_worst_and_by_hand():
    labels = [1, 0, 1, 0]
    assert evaluate.ndcg(labels, [0.9, 0.1, 0.8, 0.2], k=5) == 1.0  # both 👍 first
    # Order: 0, 0, 1, 1 -> 👍 at ranks 3 and 4
    worst = (1 / math.log2(4) + 1 / math.log2(5)) / (1 + 1 / math.log2(3))
    assert evaluate.ndcg(labels, [0.1, 0.9, 0.2, 0.8], k=5) == pytest.approx(worst)


def test_ndcg_only_counts_the_top_k():
    labels = [0, 0, 1]
    assert evaluate.ndcg(labels, [3, 2, 1], k=2) == 0.0  # the 👍 is third
    assert evaluate.ndcg(labels, [3, 2, 1], k=3) == pytest.approx(1 / math.log2(4))


def test_random_baseline_sits_between_worst_and_perfect():
    rng = np.random.default_rng(0)
    value = evaluate.random_ndcg([1, 0, 0, 0, 0, 0, 0, 0, 0, 0], k=5, rng=rng)
    assert 0.2 < value < 0.5


def row(profile_id, label, title):
    return {
        "profile_id": profile_id,
        "profile_text": f"profile {profile_id}",
        "title": title,
        "abstract": "abstract",
        "label": label,
        "rated_at": "2024-10-03T10:00:00",
        "item_id": "arxiv:2409.01234",
    }


def test_users_need_a_liked_and_a_disliked_paper():
    rows = [row("a", 1, "A1"), row("a", 0, "A2"), row("b", 1, "B1"), row("c", 0, "C1")]
    users, dropped = evaluate.group_users(rows)
    assert dropped == 2
    assert users == [
        {
            "profile": "profile a",
            "papers": ["A1\nabstract", "A2\nabstract"],
            "labels": [1, 0],
            "rated": ["2024-10", "2024-10"],
            "arxiv": ["2024-09", "2024-09"],
        }
    ]


def test_bm25_ranks_the_paper_sharing_the_profiles_words_first():
    users = [
        {
            "profile": "graph neural networks",
            "papers": [
                "Graph neural networks for molecules\nabstract",
                "Speech recognition at scale\nabstract",
                "Protein folding\nabstract",
            ],
            "labels": [1, 0, 0],
        }
    ]
    scores = evaluate.bm25_scores(users)[0]
    assert scores[0] > scores[1] and scores[0] > scores[2]


def test_summary_interval_contains_the_mean():
    per_user = np.array([0.2, 0.4, 0.6, 0.8])
    resamples = np.random.default_rng(0).integers(0, 4, size=(1000, 4))
    result = evaluate.summary(per_user, resamples)
    assert result["mean"] == 0.5
    assert result["ci95"][0] < 0.5 < result["ci95"][1]


def test_accepts_the_pipelines_arguments():
    args = evaluate.parse_args(
        [
            "--data",
            "gs://b/training-data/s1/",
            "--model",
            "gs://b/models/r1/model/",
            "--out",
            "gs://b/models/r1/metrics.json",
        ]
    )
    assert args.model == "gs://b/models/r1/model/"


def test_arxiv_month_from_new_style_ids_only():
    assert evaluate.arxiv_month("arxiv:2411.07650") == "2024-11"
    assert evaluate.arxiv_month("arxiv:2411.07650v2") == "2024-11"
    assert evaluate.arxiv_month("arxiv:cs/0501001") == ""


def test_subset_keeps_only_users_with_both_labels_left():
    users = [
        {"labels": [1, 0, 1], "rated": ["2024-09", "2024-09", "2024-10"]},
        {"labels": [1, 0], "rated": ["2024-09", "2024-10"]},  # one label per month: dropped
    ]
    scores = {"base": [[0.9, 0.1, 0.5], [0.2, 0.8]], "fine_tuned": [[0.1, 0.9, 0.5], [0.8, 0.2]]}
    rng = np.random.default_rng(0)
    result = evaluate.score_subset(users, scores, lambda u, i: u["rated"][i] == "2024-09", 50, rng)
    assert result["users"] == 1
    ndcg5 = result["metrics"]["ndcg@5"]
    assert ndcg5["base"]["mean"] == 1.0 and ndcg5["fine_tuned"]["mean"] < 1.0
    assert ndcg5["fine_tuned_minus_base"]["mean"] < 0
    assert evaluate.score_subset(users, scores, lambda u, i: False, 50, rng) is None


class FakeModel:
    """Stands in for SentenceTransformer: a word's presence decides each vector."""

    def __init__(self, *args, **kwargs):
        self.prompts = []

    def encode(self, texts, prompt=None, batch_size=32, normalize_embeddings=True):
        self.prompts.append(prompt)
        vectors = np.array([[1.0, 0.1] if "graphs" in t else [0.1, 1.0] for t in texts])
        return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def test_embedding_scores_put_the_profile_instruction_on_profiles_only():
    model = FakeModel()
    users = [
        {"profile": "I study graphs", "papers": ["graphs paper", "speech paper"], "labels": [1, 0]}
    ]
    [scores] = evaluate.embedding_scores(model, users, batch_size=8)
    assert scores[0] > scores[1]
    assert model.prompts == [evaluate.PROFILE_PROMPT, None]  # profiles, then papers


def eval_row(profile_id, label, title, rated_at, item_id):
    return {"profile_id": profile_id, "profile_text": f"profile {profile_id} graphs", "title": title,
            "abstract": "abstract", "label": label, "rated_at": rated_at, "item_id": item_id}  # fmt: skip


def two_users(first, second):
    """Two users' rows: the first has a 👎 from before the cutoff, so no fresh 👎."""
    return [
        eval_row(first, 1, "graphs one", "2024-09-02", "arxiv:2409.00001"),
        eval_row(first, 0, "speech one", "2024-09-03", "arxiv:2408.00002"),
        eval_row(first, 1, "graphs two", "2024-10-01", "arxiv:2410.00003"),
        eval_row(second, 0, "speech two", "2024-10-02", "arxiv:2410.00004"),
        eval_row(second, 1, "graphs three", "2024-10-03", "arxiv:2410.00005"),
    ]


def test_val_halves_are_fixed_and_about_even():
    assert [evaluate.val_half(p) for p in "abcd"] == ["val2", "val2", "val1", "val1"]
    ids = [f"scholar_inbox:{i}" for i in range(1000)]
    assert 450 < sum(evaluate.val_half(p) == "val1" for p in ids) < 550


def test_read_split_cuts_val_in_two_and_keeps_test_whole(tmp_path):
    val = two_users("a", "b") + two_users("c", "d")  # a, b in val2; c, d in val1
    (tmp_path / "val.jsonl").write_text("\n".join(json.dumps(r) for r in val))
    (tmp_path / "test.jsonl").write_text("\n".join(json.dumps(r) for r in val))
    val1, val2 = evaluate.read_split(tmp_path, "val1"), evaluate.read_split(tmp_path, "val2")
    assert {r["profile_id"] for r in val1} == {"c", "d"}
    assert {r["profile_id"] for r in val2} == {"a", "b"}
    assert len(val1) + len(val2) == len(val) == len(evaluate.read_split(tmp_path, "test"))


def test_main_writes_metrics_for_every_split(tmp_path, monkeypatch):
    rows = two_users("a", "b")
    (tmp_path / "test.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    val = rows + two_users("c", "d")  # a, b in val2; c, d in val1
    (tmp_path / "val.jsonl").write_text("\n".join(json.dumps(r) for r in val))
    (tmp_path / "manifest.json").write_text(json.dumps({"params": {"cutoff": "2024-09-01"}}))
    loaded = []
    monkeypatch.setattr(
        evaluate, "SentenceTransformer", lambda path, **k: loaded.append(path) or FakeModel()
    )
    out = tmp_path / "run" / "metrics.json"
    argv = ["evaluate.py", "--data", str(tmp_path), "--model", str(tmp_path / "model"),
            "--out", str(out), "--bootstrap", "20", "--device", "cpu"]  # fmt: skip
    monkeypatch.setattr("sys.argv", argv)
    evaluate.main()
    result = json.loads(out.read_text())
    assert loaded == ["Qwen/Qwen3-Embedding-0.6B", str(tmp_path / "model")]  # once each
    assert result["cutoff"] == "2024-09" and result["users"] == 2
    metrics = result["metrics"]["ndcg@5"]
    assert {"random", "bm25", "base", "fine_tuned", "fine_tuned_minus_base"} <= set(metrics)
    assert metrics["base"]["mean"] == 1.0  # the fake ranks every graphs paper first
    assert set(result["splits"]) == {"test", "val1", "val2"}  # no whole "val" to choose on
    assert result["splits"]["val1"]["all"]["users"] == result["splits"]["val2"]["all"]["users"] == 2
    val2 = result["splits"]["val2"]
    assert set(val2["by_month"]) == {"2024-09", "2024-10"}
    # a's only 👎 is from 2024-08, before the cutoff: a has no fresh 👎 left, so only b counts.
    assert val2["fresh"]["users"] == 1


def test_main_stops_when_no_user_can_be_scored(tmp_path, monkeypatch):
    rows = [eval_row("a", 1, "graphs one", "2024-09-02", "arxiv:2409.00001")]
    for split in ("test", "val"):
        (tmp_path / f"{split}.jsonl").write_text(json.dumps(rows[0]))
    argv = [
        "evaluate.py",
        "--data",
        str(tmp_path),
        "--model",
        "base",
        "--out",
        str(tmp_path / "m.json"),
    ]
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit, match="no test user"):
        evaluate.main()
