"""The training pipeline on Vertex AI: prepare data -> train -> evaluate -> register (ADRs 0022, 0026).

Each step is a container that reads and writes gs://rumi-ac215-ml. Until the real images exist,
a step runs placeholder.py in a plain Python image with the same arguments.

    uv run python pipeline.py --run --no-gpu   # train on CPU: tests the wiring when no L4 is free
    uv run python pipeline.py                  # compile to pipeline.yaml only
    uv run python pipeline.py --run            # compile and submit to Vertex AI
    uv run python pipeline.py --run --snapshot 20261105-200   # reuse a snapshot, skip prepare
"""

import argparse
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from kfp import compiler, dsl
from register import register

PROJECT = "rumi-ac215"
REGION = "us-east4"  # ADR 0020: the bucket, images, embed and the Model Registry
TRAINING_REGION = "us-central1"  # ADR 0027: the pipeline runs here; us-east4 had no free L4
BUCKET = "gs://rumi-ac215-ml"
SERVICE_ACCOUNT = f"rumi-pipeline@{PROJECT}.iam.gserviceaccount.com"
BASE_MODEL = "Qwen/Qwen3-Embedding-0.6B"
BASE_REVISION = "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3"  # same as embed and index

# Real images replace these as they're built: (image, command). An empty command uses the
# image's own entrypoint, which takes the step's arguments.
PLACEHOLDER = (
    "python:3.12-slim-bookworm",
    ["python", "-c", Path(__file__).with_name("placeholder.py").read_text()],
)
# src/train/: one image for both steps, tagged with the commit it was built from.
TRAIN_IMAGE = "us-east4-docker.pkg.dev/rumi-ac215/rumi/train:2d3f239"
IMAGES = {
    "prepare-data": PLACEHOLDER,  # Rachel
    "train": (TRAIN_IMAGE, []),  # the image's entrypoint: python train.py
    "evaluate": (TRAIN_IMAGE, ["python", "evaluate.py"]),
}


def step(name: str, args: list[str]):
    """A pipeline step running IMAGES[name] with these arguments."""
    image, command = IMAGES[name]
    if command == PLACEHOLDER[1]:
        command = [*command, name]  # placeholder.py needs to know which step it plays

    def component():
        return dsl.ContainerSpec(image=image, command=command or None, args=args)

    component.__name__ = name.replace("-", "_")  # each step gets its own component name
    return dsl.container_component(component)


def on_l4(task) -> None:
    """Run a step on one L4 (g2-standard-8): our Vertex training quota in us-central1 is one L4,
    and train and evaluate run one after the other, so they never need two at once."""
    task.set_accelerator_type("NVIDIA_L4").set_accelerator_limit(1)
    task.set_cpu_limit("8").set_memory_limit("32G")


def build(
    run_id: str,
    snapshot: str,
    prepare: bool,
    hparams: dict,
    gpu: bool = True,
    serving_image: str = "",
) -> dsl.graph_component.GraphComponent:
    data = f"{BUCKET}/training-data/{snapshot}/"
    model_dir = f"{BUCKET}/models/{run_id}/"

    @dsl.pipeline(name="rumi-training")
    def pipeline():
        prepare_task = step("prepare-data", ["--out", data])() if prepare else None

        train_task = step(
            "train",
            [
                "--data",
                data,
                "--base-model",
                BASE_MODEL,
                "--base-revision",
                BASE_REVISION,
                "--out",
                model_dir,
                "--epochs",
                str(hparams["epochs"]),
                "--lr",
                str(hparams["lr"]),
                "--batch-size",
                str(hparams["batch_size"]),
                "--wandb-project",
                "rumi",
            ],
        )()
        if gpu:
            on_l4(train_task)
        else:  # fine-tuning 0.6B needs ~10 GB: more than the default machine has
            train_task.set_cpu_limit("8").set_memory_limit("32G")
        if prepare_task:
            train_task.after(prepare_task)

        eval_args = [
            "--data",
            data,
            "--model",
            f"{model_dir}model/",
            "--out",
            f"{model_dir}metrics.json",
        ]
        eval_task = step("evaluate", eval_args)().after(train_task)
        if gpu:  # embeds every test user's papers with two models: hours on a CPU at full size
            on_l4(eval_task)

        register(
            metrics=f"{model_dir}metrics.json",
            model=f"{model_dir}model/",
            run_id=run_id,
            serving_image=serving_image,
            project=PROJECT,
            region=REGION,
        ).set_display_name("register").after(eval_task)

    return pipeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true", help="submit to Vertex AI after compiling")
    parser.add_argument("--snapshot", help="an existing training-data snapshot; skips prepare")
    parser.add_argument("--no-gpu", action="store_true", help="train on CPU (wiring tests)")
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--batch-size", type=int, default=32)
    args = parser.parse_args()

    git = ["git", "rev-parse", "--short", "HEAD"]
    commit = subprocess.run(git, check=False, capture_output=True, text=True).stdout.strip()
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{commit or 'unknown'}"
    hparams = {"epochs": args.epochs, "lr": args.lr, "batch_size": args.batch_size}
    # The image embed serves now: the Model Registry needs one for each model it records.
    describe = ["gcloud", "run", "services", "describe", "embed", f"--region={REGION}"]
    describe += [f"--project={PROJECT}", "--format=value(spec.template.spec.containers[0].image)"]
    found = subprocess.run(describe, check=True, capture_output=True, text=True)
    serving_image = found.stdout.strip()
    pipeline = build(
        run_id,
        args.snapshot or run_id,
        prepare=not args.snapshot,
        hparams=hparams,
        gpu=not args.no_gpu,
        serving_image=serving_image,
    )
    compiler.Compiler().compile(pipeline, "pipeline.yaml")
    print(f"run {run_id}: compiled pipeline.yaml")

    if args.run:
        from google.cloud import aiplatform  # only needed to submit

        aiplatform.init(project=PROJECT, location=TRAINING_REGION)  # every step runs there
        job = aiplatform.PipelineJob(
            display_name=f"rumi-training-{run_id}",
            template_path="pipeline.yaml",
            pipeline_root=f"{BUCKET}/pipeline_root",
            job_id=f"rumi-training-{run_id}",
            enable_caching=False,  # every run retrains; outputs are keyed by run_id anyway
        )
        job.submit(service_account=SERVICE_ACCOUNT)  # prints the run's console link


if __name__ == "__main__":
    main()
