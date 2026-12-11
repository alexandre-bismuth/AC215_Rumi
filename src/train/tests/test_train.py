import errno
import shutil
from pathlib import Path
from types import SimpleNamespace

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
    assert triplets == {"profile": [], "liked": [], "disliked": [], "label": []}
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


def test_user_weights_from_one_per_like_to_one_per_user():
    triplets = {"label": [4.0] * 4 + [1.0]}  # a user with 4 👍, another with 1
    train.user_weights(triplets, 1.0)
    assert triplets["label"] == [1.0] * 5
    triplets = {"label": [4.0] * 4 + [1.0]}
    train.user_weights(triplets, 0.0)  # each user's total is the same
    assert sum(triplets["label"][:4]) == pytest.approx(triplets["label"][4])
    assert sum(triplets["label"]) == pytest.approx(5)  # weights average 1
    triplets = {"label": [4.0] * 4 + [1.0]}
    train.user_weights(triplets, 0.5)  # in between: the 4-👍 user counts sqrt(4) = 2 times more
    assert sum(triplets["label"][:4]) == pytest.approx(2 * triplets["label"][4])


def test_weighted_loss_matches_the_library_with_equal_weights():
    import torch
    from sentence_transformers import util
    from sentence_transformers.sentence_transformer.losses import MultipleNegativesRankingLoss

    torch.manual_seed(0)
    embeddings = [torch.randn(4, 8), torch.randn(4, 8), torch.randn(4, 8)]
    ours = train.WeightedRankingLoss.compute_loss_from_embeddings
    library = MultipleNegativesRankingLoss.compute_loss_from_embeddings
    loss = train.WeightedRankingLoss.__new__(train.WeightedRankingLoss)
    torch.nn.Module.__init__(loss)
    defaults = MultipleNegativesRankingLoss.__new__(MultipleNegativesRankingLoss)
    torch.nn.Module.__init__(defaults)
    for module in (loss, defaults):  # the library's defaults, without loading a model
        module.scale, module.similarity_fct = 20.0, util.cos_sim
        module.gather_across_devices, module.directions = False, ("query_to_doc",)
        module.partition_mode, module.hardness_mode, module.hardness_strength = "joint", None, 0.0
    ones = torch.ones(4)
    assert ours(loss, embeddings, ones) == pytest.approx(library(defaults, embeddings, ones).item())
    # a row with weight 0 no longer counts
    weights = torch.tensor([2.0, 0.0, 1.0, 1.0])
    assert ours(loss, embeddings, weights) != pytest.approx(ours(loss, embeddings, ones).item())


def test_cuda_used_when_a_gpu_answers(monkeypatch):
    monkeypatch.setattr(train.torch.cuda, "init", lambda: None)
    monkeypatch.setattr(train.torch.cuda, "get_device_name", lambda: "NVIDIA L4")
    assert train.pick_device("cuda") == "cuda"


def test_read_jsonl_skips_blank_lines_and_missing_files(tmp_path):
    path = tmp_path / "rows.jsonl"
    path.write_text('{"a": 1}\n\n{"a": 2}\n')
    assert train.read_jsonl(path) == [{"a": 1}, {"a": 2}]
    assert train.read_jsonl(tmp_path / "missing.jsonl") == []  # a snapshot without val.jsonl


def test_wandb_key_from_the_environment(monkeypatch):
    monkeypatch.setenv("WANDB_API_KEY", "local-key")
    assert train.wandb_key() == "local-key"


def test_wandb_key_from_secret_manager(monkeypatch):
    from google.cloud import secretmanager

    class FakeClient:
        def access_secret_version(self, name):
            assert name == "projects/rumi-ac215/secrets/wandb-api-key/versions/latest"
            payload = type("Payload", (), {"data": b"vertex-key\n"})
            return type("Response", (), {"payload": payload})

    monkeypatch.delenv("WANDB_API_KEY", raising=False)
    monkeypatch.setattr(secretmanager, "SecretManagerServiceClient", FakeClient)
    assert train.wandb_key() == "vertex-key"


def test_checkpoints_are_copied_to_the_bucket_keeping_only_the_latest(tmp_path):
    local, bucket = tmp_path / "local", tmp_path / "bucket"
    for step in (2, 4):
        (local / f"checkpoint-{step}").mkdir(parents=True)
        (local / f"checkpoint-{step}" / "model.safetensors").write_text(str(step))
    args = SimpleNamespace(output_dir=str(local))
    copy = train.CopyCheckpoints(bucket)
    assert train.last_checkpoint(bucket) is None  # a first attempt starts from scratch
    for step in (2, 4):
        copy.on_save(args, SimpleNamespace(global_step=step, max_steps=8), None)
    assert train.last_checkpoint(bucket) == str(bucket / "checkpoint-4")  # what a retry resumes
    assert [p.name for p in bucket.glob("checkpoint-*")] == ["checkpoint-4"]
    # The run's last step: the model is saved right after, so nothing is copied.
    copy.on_save(args, SimpleNamespace(global_step=8, max_steps=8), None)
    assert (bucket / "latest").read_text() == "checkpoint-4"


def test_checkpoints_reach_a_bucket_mount_that_refuses_permission_changes(tmp_path, monkeypatch):
    """Vertex's /gcs/ mount stores the files but refuses chmod and utime, which copytree also
    does: that stopped the first real run with checkpoints at its first save."""
    local, bucket = tmp_path / "local", tmp_path / "bucket"
    (local / "checkpoint-2" / "1_Pooling").mkdir(parents=True)
    (local / "checkpoint-2" / "model.safetensors").write_text("weights")
    (local / "checkpoint-2" / "1_Pooling" / "config.json").write_text("{}")

    def refuse(*args, **kwargs):
        raise OSError(errno.EPERM, "Operation not permitted")

    monkeypatch.setattr(shutil, "copystat", refuse)
    monkeypatch.setattr(shutil, "copymode", refuse)
    args = SimpleNamespace(output_dir=str(local))
    train.CopyCheckpoints(bucket).on_save(args, SimpleNamespace(global_step=2, max_steps=8), None)
    assert (bucket / "checkpoint-2" / "model.safetensors").read_text() == "weights"
    assert (bucket / "checkpoint-2" / "1_Pooling" / "config.json").read_text() == "{}"
    assert train.last_checkpoint(bucket) == str(bucket / "checkpoint-2")
