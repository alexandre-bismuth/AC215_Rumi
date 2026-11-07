from pathlib import Path

import pytest

import train


def row(profile_id: str, label: int, title: str) -> dict:
    return {
        "profile_id": profile_id,
        "profile_text": f"profile of {profile_id}",
        "title": title,
        "abstract": "An abstract.",
        "label": label,
    }


def test_triplet_per_liked_paper_with_the_users_own_disliked():
    rows = [
        row("a", 1, "A1"),
        row("a", 1, "A2"),
        row("a", 1, "A3"),
        row("a", 0, "Ax"),
        row("a", 0, "Ay"),
        row("b", 1, "B1"),
        row("b", 0, "Bx"),
    ]
    triplets, skipped = train.build_triplets(rows)
    assert skipped == 0
    assert triplets["profile"] == ["profile of a"] * 3 + ["profile of b"]
    assert triplets["liked"] == [
        "A1\nAn abstract.",
        "A2\nAn abstract.",
        "A3\nAn abstract.",
        "B1\nAn abstract.",
    ]
    # a's two dislikes are reused in turn; b gets its own, never a's
    assert triplets["disliked"] == [
        "Ax\nAn abstract.",
        "Ay\nAn abstract.",
        "Ax\nAn abstract.",
        "Bx\nAn abstract.",
    ]


def test_user_without_dislikes_is_skipped_and_counted():
    rows = [row("a", 1, "A1"), row("a", 1, "A2"), row("b", 1, "B1"), row("b", 0, "Bx")]
    triplets, skipped = train.build_triplets(rows)
    assert skipped == 2
    assert triplets["profile"] == ["profile of b"]


def test_user_with_only_dislikes_gives_nothing():
    triplets, skipped = train.build_triplets([row("a", 0, "Ax")])
    assert triplets == {"profile": [], "liked": [], "disliked": []}
    assert skipped == 0


def test_gs_paths_map_to_the_vertex_bucket_mount():
    assert train.local_path("gs://rumi-ac215-ml/models/r1/") == Path("/gcs/rumi-ac215-ml/models/r1")
    assert train.local_path("/tmp/data") == Path("/tmp/data")


def test_accepts_the_pipelines_arguments():
    # The exact list src/pipeline/pipeline.py passes to the train step.
    args = train.parse_args(
        [
            "--data",
            "gs://rumi-ac215-ml/training-data/s1/",
            "--base-model",
            "Qwen/Qwen3-Embedding-0.6B",
            "--base-revision",
            "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
            "--out",
            "gs://rumi-ac215-ml/models/r1/",
            "--epochs",
            "1",
            "--lr",
            "2e-05",
            "--batch-size",
            "32",
            "--wandb-project",
            "rumi",
        ]
    )
    assert (args.epochs, args.lr, args.batch_size) == (1, 2e-5, 32)
    assert args.wandb_project == "rumi"


def test_cuda_requested_without_a_gpu_stops(monkeypatch):
    def no_driver():
        raise RuntimeError("no driver")

    monkeypatch.setattr(train.torch.cuda, "init", no_driver)
    with pytest.raises(SystemExit, match="no usable GPU: no driver"):
        train.pick_device("cuda")
    assert train.pick_device("cpu") == "cpu"


def test_cap_keeps_a_random_few_liked_papers_per_user():
    rows = [row("a", 1, f"A{i}") for i in range(10)] + [row("a", 0, "Ax")]
    rows += [row("b", 1, "B1"), row("b", 0, "Bx")]
    triplets, _ = train.build_triplets(rows, per_user=3, seed=1)
    assert triplets["profile"] == ["profile of a"] * 3 + ["profile of b"]
    assert triplets == train.build_triplets(rows, per_user=3, seed=1)[0]  # same seed, same rows
    assert triplets != train.build_triplets(rows, per_user=3, seed=2)[0]
