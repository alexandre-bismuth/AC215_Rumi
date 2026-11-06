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
    }


def test_users_need_a_liked_and_a_disliked_paper():
    rows = [row("a", 1, "A1"), row("a", 0, "A2"), row("b", 1, "B1"), row("c", 0, "C1")]
    users, dropped = evaluate.group_users(rows)
    assert dropped == 2
    assert users == [
        {"profile": "profile a", "papers": ["A1\nabstract", "A2\nabstract"], "labels": [1, 0]}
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
