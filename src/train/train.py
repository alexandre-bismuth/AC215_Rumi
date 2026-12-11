"""train: fine-tunes Qwen3-Embedding-0.6B so a researcher's profile lands near the papers they liked.

Reads:  <data>/train.jsonl and <data>/val.jsonl, one row per (user, paper, rating)
Writes: <out>/model/ (the fine-tuned model) and <out>/manifest.json (what produced it);
        while it runs, <out>/checkpoints/, which a restarted job resumes from

    python train.py --data <dir> --out <dir> [--epochs 1 --lr 2e-5 --batch-size 32]
                    [--wandb-project rumi]

On Vertex AI, gs:// paths are read and written through the bucket mount at /gcs/.
"""

import argparse
import json
import logging
import os
import random
import shutil
import tempfile
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import torch
import torch.nn.functional as F
from datasets import Dataset
from sentence_transformers import SentenceTransformer
from sentence_transformers.sentence_transformer.losses import MultipleNegativesRankingLoss
from sentence_transformers.sentence_transformer.trainer import SentenceTransformerTrainer
from sentence_transformers.sentence_transformer.training_args import (
    BatchSamplers,
    SentenceTransformerTrainingArguments,
)
from transformers import TrainerCallback

log = logging.getLogger("train")

PROJECT = "rumi-ac215"
MAX_TOKENS = 512  # same limit as embed
# A batch holds at most one row per user (see BatchSamplers.NO_DUPLICATES below), so a user with
# hundreds of 👍 ends up alone in tiny batches at the end of the epoch. Capping each user's 👍
# keeps batches full and weighs users more equally, as evaluate does.
TRAIN_PER_USER = 32  # full snapshot: median user 17 👍, top 10% of users hold 43% of them
VAL_PER_USER = 8  # validation only tracks the loss: a smaller, balanced set is enough
# We compared this cap (16, 32, 64) with weighting every 👍 by n^(power - 1), n being its
# user's 👍: power 0 gives every user the same total weight, 0.5 a user's total grows as sqrt(n).
# Qwen3-Embedding puts an instruction before each query (not before documents). Ours says what
# the query is: a researcher's profile, looking for papers to read.
PROFILE_PROMPT = (
    "Instruct: Given a researcher's profile, retrieve papers they would want to read\nQuery: "
)


def local_path(uri: str) -> Path:
    """Vertex AI mounts every bucket at /gcs/<bucket>/, so gs:// paths become plain files."""
    return Path(uri.replace("gs://", "/gcs/", 1))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def paper_text(row: dict) -> str:
    """What the model sees for a paper: its title, then its abstract."""
    return f"{row['title']}\n{row['abstract']}"


def build_triplets(
    rows: list[dict], per_user: int | None = None, seed: int = 0
) -> tuple[dict[str, list[str]], int]:
    """One (profile, liked paper, disliked paper) triplet per 👍, using the same user's 👎.

    A user's 👎 are the "hard negatives": papers that looked close enough to be shown to them,
    and still got rejected. They are reused in turn if the user has fewer 👎 than 👍.
    With per_user, a user with more 👍 keeps a random per_user of them (the same for a seed).
    Returns the triplets and how many 👍 were skipped because their user has no 👎 at all.
    """
    rng = random.Random(seed)
    by_profile = defaultdict(lambda: {"text": "", "liked": [], "disliked": []})
    for row in rows:
        profile = by_profile[row["profile_id"]]
        profile["text"] = row["profile_text"]
        profile["liked" if row["label"] == 1 else "disliked"].append(paper_text(row))

    triplets = {"profile": [], "liked": [], "disliked": [], "label": []}
    skipped = 0
    for profile in by_profile.values():
        if not profile["disliked"]:
            skipped += len(profile["liked"])
            continue
        liked_papers = profile["liked"]
        if per_user and len(liked_papers) > per_user:
            kept = sorted(rng.sample(range(len(liked_papers)), per_user))
            liked_papers = [liked_papers[i] for i in kept]
        for i, liked in enumerate(liked_papers):
            triplets["label"].append(float(len(liked_papers)))  # the user's 👍, for user_weights
            triplets["profile"].append(profile["text"])
            triplets["liked"].append(liked)
            triplets["disliked"].append(profile["disliked"][i % len(profile["disliked"])])
    return triplets, skipped


def user_weights(triplets: dict[str, list], power: float) -> None:
    """Weights each triplet by n^(power - 1), n being its user's 👍, scaled to average 1 so the
    learning rate means the same. power 1: every 👍 counts the same (no weighting); 0: every user
    counts the same (1/n); 0.5: in between, as temperature sampling does for languages of very
    different sizes (Arivazhagan et al. 2019, XLM). The weight goes in the "label" column."""
    weights = [n ** (power - 1) for n in triplets["label"]]
    mean = sum(weights) / len(weights) if weights else 1.0
    triplets["label"] = [w / mean for w in weights]


class WeightedRankingLoss(MultipleNegativesRankingLoss):
    """MultipleNegativesRankingLoss (InfoNCE) with each row's term multiplied by its weight.

    For each profile: cross-entropy of its liked paper against every paper in the batch (all
    liked and disliked ones), as the library computes it with its default settings."""

    def compute_loss_from_embeddings(self, embeddings: list[torch.Tensor], labels: torch.Tensor):
        profiles, papers = embeddings[0], torch.cat(embeddings[1:])
        scores = self.similarity_fct(profiles, papers) * self.scale
        own = torch.arange(len(profiles), device=scores.device)  # row i's liked paper is paper i
        per_row = F.cross_entropy(scores, own, reduction="none")
        return (per_row * labels.to(per_row.dtype)).mean()


def copy_files(source: Path, target: Path) -> None:
    """Copies a folder's files into `target`, their contents only. The mounted bucket refuses the
    permissions and times that shutil.copytree also copies ("Operation not permitted"), which
    stopped every run at its first checkpoint."""
    for file in source.rglob("*"):
        if file.is_file():
            copy = target / file.relative_to(source)
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, copy)


class CopyCheckpoints(TrainerCallback):
    """Copies each checkpoint the trainer saves on local disk to `folder` in the bucket, so a job
    that fails or is restarted resumes from it instead of starting over. `latest` is written once
    the copy is complete, so a half-copied checkpoint is never resumed from."""

    def __init__(self, folder: Path):
        self.folder = folder

    def on_save(self, args, state, control, **kwargs):
        if state.global_step >= state.max_steps:
            return  # the end of the run: the model itself is saved next
        name = f"checkpoint-{state.global_step}"
        copy_files(Path(args.output_dir) / name, self.folder / name)
        (self.folder / "latest").write_text(name)
        for old in self.folder.glob("checkpoint-*"):
            if old.name != name:
                shutil.rmtree(old)


def last_checkpoint(folder: Path) -> str | None:
    """The checkpoint an earlier attempt of this run copied to the bucket, if any: Vertex runs a
    failed step once more (pipeline.py), and it resumes from there."""
    latest = folder / "latest"
    if not latest.exists():
        return None
    log.info("resuming from %s", folder / latest.read_text())
    return str(folder / latest.read_text())


def wandb_key() -> str:
    """The W&B key: from the environment locally, from Secret Manager on Vertex AI."""
    if key := os.environ.get("WANDB_API_KEY"):
        return key
    from google.cloud import secretmanager  # only needed on GCP

    name = f"projects/{PROJECT}/secrets/wandb-api-key/versions/latest"
    response = secretmanager.SecretManagerServiceClient().access_secret_version(name=name)
    return response.payload.data.decode().strip()


def pick_device(wanted: str) -> str:
    """The device to run on. With "cuda" (the pipeline's L4 steps), stop at once if no GPU is
    usable instead of falling back to the CPU: one run trained on the CPU unnoticed."""
    if wanted == "cpu" or (wanted == "auto" and not torch.cuda.is_available()):
        return "cpu"
    try:
        torch.cuda.init()  # raises with the reason: no driver found, driver too old, ...
    except Exception as e:
        cuda = torch.version.cuda
        raise SystemExit(f"no usable GPU: {e} (torch {torch.__version__}, CUDA {cuda})") from e
    log.info("GPU: %s", torch.cuda.get_device_name())
    return "cuda"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """The arguments the training pipeline passes (src/pipeline/pipeline.py), plus --seed."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True, help="training-data snapshot folder")
    parser.add_argument("--base-model", default="Qwen/Qwen3-Embedding-0.6B")
    parser.add_argument("--base-revision", default="97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3")
    parser.add_argument("--out", required=True, help="run folder: gets model/ and manifest.json")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--per-user", type=int, default=TRAIN_PER_USER, help="0: no cap")
    parser.add_argument("--user-weight-power", type=float, default=1.0, help="1: no weighting")
    parser.add_argument("--wandb-project", help="log the run to W&B (omit to skip)")
    parser.add_argument("--device", choices=["auto", "cuda", "cpu"], default="auto")
    return parser.parse_args(argv)


def main() -> None:
    args = parse_args()
    started = datetime.now(UTC)
    data, out = local_path(args.data), local_path(args.out)
    run_id = out.name
    checkpoints = out / "checkpoints"
    resume = last_checkpoint(checkpoints)

    # 1. Data: triplets from the train and validation users.
    cap = args.per_user or None
    train, skipped = build_triplets(read_jsonl(data / "train.jsonl"), cap, args.seed)
    val, _ = build_triplets(read_jsonl(data / "val.jsonl"), VAL_PER_USER, args.seed)
    user_weights(train, args.user_weight_power)
    user_weights(val, 1.0)  # validation stays unweighted, so every run's loss is comparable
    log.info(
        "%d training triplets (%d 👍 skipped: user has no 👎), %d validation",
        len(train["profile"]),
        skipped,
        len(val["profile"]),
    )
    if not train["profile"]:
        raise SystemExit(f"no training triplets in {data}")

    # 2. Model. On the GPU: float32 weights with bfloat16 math (mixed precision), the stable way
    # to fine-tune; gradient checkpointing recomputes activations instead of storing them, so
    # batches of 32 long texts fit in the L4's 24 GB. On CPU (local tests): plain float32.
    gpu = pick_device(args.device) == "cuda"
    # The weights are stored in bfloat16, so float32 must be asked for explicitly.
    model = SentenceTransformer(
        args.base_model,
        revision=args.base_revision,
        device="cuda" if gpu else "cpu",
        model_kwargs={"dtype": torch.float32},
    )
    model.max_seq_length = MAX_TOKENS
    model.prompts["profile"] = PROFILE_PROMPT  # saved with the model, for evaluate and embed

    # InfoNCE: for each profile, the liked paper must score higher than its disliked paper and
    # than every other paper in the batch (the other users' papers: "in-batch negatives").
    loss = WeightedRankingLoss(model)

    if args.wandb_project:
        import wandb

        os.environ["WANDB_API_KEY"] = wandb_key()
        # The run's id is its W&B id too, so a resumed attempt continues the same curves.
        wandb.init(
            project=args.wandb_project, name=run_id, id=run_id, resume="allow", config=vars(args)
        )

    training_args = SentenceTransformerTrainingArguments(
        # Checkpoints go to local disk first (fast), then CopyCheckpoints copies them to the bucket.
        output_dir=tempfile.mkdtemp(),
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        warmup_steps=0.1,  # ramp the learning rate up over the first 10% of steps
        per_device_train_batch_size=args.batch_size,
        per_device_eval_batch_size=args.batch_size,
        # No two rows with the same text in a batch: two rows of the same user would otherwise
        # treat that user's own liked paper as a negative.
        batch_sampler=BatchSamplers.NO_DUPLICATES,
        prompts={"profile": PROFILE_PROMPT},  # the instruction goes on the profile column only
        bf16=gpu,
        gradient_checkpointing=gpu,
        use_cpu=not gpu,  # without a CUDA GPU, the CPU (a Mac's MPS GPU runs out of memory)
        eval_strategy="steps" if val["profile"] else "no",
        eval_steps=0.25,  # validation loss 4 times per run: each pass costs minutes
        logging_steps=0.02,  # training loss 50 times per run
        save_strategy="steps",
        save_steps=0.25,  # a quarter of the run at most is lost if the job fails
        save_total_limit=1,  # one full checkpoint (weights and optimizer) is ~7 GB
        report_to="wandb" if args.wandb_project else "none",
        run_name=run_id,
        seed=args.seed,
    )
    trainer = SentenceTransformerTrainer(
        model=model,
        args=training_args,
        train_dataset=Dataset.from_dict(train),
        eval_dataset=Dataset.from_dict(val) if val["profile"] else None,
        loss=loss,
        callbacks=[CopyCheckpoints(checkpoints)],
    )

    # 3. Train, measuring the validation loss before and after.
    val_loss_before = trainer.evaluate()["eval_loss"] if val["profile"] else None
    start = time.perf_counter()
    result = trainer.train(resume_from_checkpoint=resume)
    seconds = time.perf_counter() - start
    val_loss_after = trainer.evaluate()["eval_loss"] if val["profile"] else None
    log.info(
        "trained in %.0f s; validation loss %s -> %s", seconds, val_loss_before, val_loss_after
    )

    # 4. Save in bfloat16, like the base model: half the size of float32, and what embed runs.
    model.to(torch.bfloat16)
    model.save(str(out / "model"))
    wandb_url = None
    if args.wandb_project:
        wandb_url = wandb.run.url
        wandb.finish()

    snapshot_manifest = data / "manifest.json"
    manifest = {
        "step": "train",
        "run_id": run_id,
        "started": started.isoformat(),
        "seconds": round(seconds),
        "git_commit": os.environ.get("GIT_COMMIT", "unknown"),
        "data": args.data,
        "data_manifest": json.loads(snapshot_manifest.read_text())
        if snapshot_manifest.exists()
        else None,
        "base_model": args.base_model,
        "base_revision": args.base_revision,
        "params": {
            "epochs": args.epochs,
            "lr": args.lr,
            "batch_size": args.batch_size,
            "seed": args.seed,
            "max_tokens": MAX_TOKENS,
            "warmup": 0.1,
            "train_per_user": cap,
            "user_weight_power": args.user_weight_power,
            "val_per_user": VAL_PER_USER,
        },
        "profile_prompt": PROFILE_PROMPT,
        "triplets": {"train": len(train["profile"]), "val": len(val["profile"])},
        "liked_skipped_no_disliked": skipped,
        "train_loss": result.training_loss,
        "val_loss": {"before": val_loss_before, "after": val_loss_after},
        "gpu": torch.cuda.get_device_name() if gpu else None,
        "train_dtype": "float32 + bfloat16 mixed precision" if gpu else "float32",
        "saved_dtype": "bfloat16",
        "wandb_url": wandb_url,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    shutil.rmtree(checkpoints, ignore_errors=True)  # the run is complete: no need to resume
    log.info("wrote %s", out / "model")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    main()
