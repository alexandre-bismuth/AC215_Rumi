"""The training pipeline on Vertex AI: prepare data -> train -> evaluate -> register (ADRs 0022, 0026).

Each step is a container that reads and writes gs://rumi-ac215-ml. Until the real images exist,
a step runs placeholder.py in a plain Python image with the same arguments.

    uv run python pipeline.py --run --no-gpu   # train on CPU: tests the wiring when no L4 is free
    uv run python pipeline.py --run --flex-start   # wait up to a day for an L4 (ADR 0027)
    uv run python pipeline.py                  # compile to pipeline.yaml only
    uv run python pipeline.py --run            # compile and submit to Vertex AI
    uv run python pipeline.py --run --snapshot 20261105-200   # reuse a snapshot, skip prepare
"""

import argparse
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from google_cloud_pipeline_components.v1.custom_job import (
    create_custom_training_job_from_component,
)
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
TRAIN_IMAGE = "us-east4-docker.pkg.dev/rumi-ac215/rumi/train:2f9f1d4"
PREPARE_IMAGE = "us-east4-docker.pkg.dev/rumi-ac215/rumi/prepare-data:b187f58"  # src/prepare_data/
IMAGES = {
    "prepare-data": (PREPARE_IMAGE, []),  # the image's entrypoint: python main.py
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


def on_l4(component, flex_start: bool = False):
    """The step on one L4 (g2-standard-8), our Vertex training quota in us-central1 (ADR 0027).
    Train and evaluate run one after the other, so they never need two at once.

    Flex-start waits up to a day for a free L4 instead of failing after ~30 minutes. It needs
    preemptible L4 quota and runs the step as a separate custom job, so it names our account.
    """
    if flex_start:
        return create_custom_training_job_from_component(
            component,
            machine_type="g2-standard-8",
            accelerator_type="NVIDIA_L4",
            accelerator_count=1,
            service_account=SERVICE_ACCOUNT,
            strategy="FLEX_START",
            max_wait_duration="86400s",
        )

    def task():
        t = component()
        t.set_accelerator_type("NVIDIA_L4").set_accelerator_limit(1)
        return t.set_cpu_limit("8").set_memory_limit("32G")

    return task


def build(
    run_id: str,
    snapshot: str,
    prepare: bool,
    hparams: dict,
    gpu: bool = True,
    serving_image: str = "",
    flex_start: bool = False,
    steps: str = "all",
) -> dsl.graph_component.GraphComponent:
    """steps: "all"; "no-register" to compare runs on val first (ADR 0029); "register" to
    register an existing run alone, once it has been chosen."""
    data = f"{BUCKET}/training-data/{snapshot}/"
    model_dir = f"{BUCKET}/models/{run_id}/"

    # On an L4, train and evaluate stop if they can't see it instead of using the CPU (ADR 0027).
    device = ["--device", "cuda" if gpu else "cpu"]

    def register_task():
        return register(
            metrics=f"{model_dir}metrics.json",
            model=f"{model_dir}model/",
            run_id=run_id,
            serving_image=serving_image,
            project=PROJECT,
            region=REGION,
        ).set_display_name("register")

    @dsl.pipeline(name="rumi-training")
    def pipeline():
        if steps == "register":
            register_task()
            return
        prepare_task = step("prepare-data", ["--out", data])() if prepare else None

        train = step(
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
                "--per-user",
                str(hparams["per_user"]),
                "--user-weight-power",
                str(hparams["user_weight_power"]),
                "--wandb-project",
                "rumi",
                *device,
            ],
        )
        train_task = (on_l4(train, flex_start) if gpu else train)()
        if not gpu:  # fine-tuning 0.6B needs ~10 GB: more than the default machine has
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
            *device,
        ]
        evaluate = step("evaluate", eval_args)
        # embeds every test user's papers with two models: hours on a CPU at full size
        eval_task = (on_l4(evaluate, flex_start) if gpu else evaluate)().after(train_task)

        if steps == "all":
            register_task().after(eval_task)

    return pipeline


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", action="store_true", help="submit to Vertex AI after compiling")
    parser.add_argument("--snapshot", help="an existing training-data snapshot; skips prepare")
    parser.add_argument("--no-gpu", action="store_true", help="train on CPU (wiring tests)")
    parser.add_argument(
        "--flex-start", action="store_true", help="wait up to a day for an L4 (ADR 0027)"
    )
    parser.add_argument(
        "--region", default=TRAINING_REGION, help="where the run goes; us-east4 has an L4 too"
    )
    parser.add_argument("--epochs", type=int, default=1)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--per-user", type=int, default=32, help="cap on a user's 👍; 0: none")
    parser.add_argument(
        "--user-weight-power", type=float, default=1.0, help="each 👍 weighs n^(power-1)"
    )
    parser.add_argument("--label", help="added to the run id, e.g. cap16 (ADR 0029)")
    parser.add_argument("--no-register", action="store_true", help="stop after evaluate")
    parser.add_argument("--register", metavar="RUN_ID", help="register this existing run alone")
    args = parser.parse_args()
    if args.flex_start and args.no_gpu:
        parser.error("--flex-start waits for an L4: it makes no sense with --no-gpu")

    git = ["git", "rev-parse", "--short", "HEAD"]
    commit = subprocess.run(git, check=False, capture_output=True, text=True).stdout.strip()
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{commit or 'unknown'}"
    if args.label:
        run_id += f"-{args.label}"
    steps = "no-register" if args.no_register else "all"
    if args.register:
        run_id, steps = args.register, "register"
    hparams = {
        "epochs": args.epochs,
        "lr": args.lr,
        "batch_size": args.batch_size,
        "per_user": args.per_user,
        "user_weight_power": args.user_weight_power,
    }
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
        flex_start=args.flex_start,
        serving_image=serving_image,
        steps=steps,
    )
    compiler.Compiler().compile(pipeline, "pipeline.yaml")
    print(f"run {run_id}: compiled pipeline.yaml")

    if args.run:
        from google.cloud import aiplatform  # only needed to submit

        aiplatform.init(project=PROJECT, location=args.region)  # every step runs there
        job = aiplatform.PipelineJob(
            display_name=f"rumi-register-{run_id}" if args.register else f"rumi-training-{run_id}",
            template_path="pipeline.yaml",
            pipeline_root=f"{BUCKET}/pipeline_root",
            job_id=f"rumi-register-{run_id}" if args.register else f"rumi-training-{run_id}",
            enable_caching=False,  # every run retrains; outputs are keyed by run_id anyway
        )
        job.submit(service_account=SERVICE_ACCOUNT)  # prints the run's console link


if __name__ == "__main__":
    main()
