"""Which embedding model is served, and which one should be, read from the Vertex AI Model Registry.

`register` gives the `champion` alias to a model that passes its rule. The `served` alias marks
the model `embed`, the database's vectors and the API use now; it moves only once all three have
switched (.github/workflows/promote.yml). No alias means the base model. So the Registry is the
one record of both, and every deploy reads the served model from here: a later deploy never puts
another model back.

    uv run python served.py                # the served model
    uv run python served.py --champion     # the champion
    uv run python served.py --version 3    # one version of rumi-embedder (a promotion's dry run)
    uv run python served.py --mark 3       # record version 3 as served; --mark base: the base model
    uv run python served.py --check-mark   # fail now if this account can't move an alias

Prints one KEY=value per line, for a workflow's $GITHUB_ENV:
    EMBED_MODEL, EMBED_MODEL_REVISION  what embed, index and the API are set to (their own names)
    MODEL_URI                          the model's folder in the bucket; empty for the base model
    MODEL_VERSION                      its version in the Registry; empty for the base model
"""

import argparse
import re

from google.api_core.exceptions import NotFound
from google.cloud import aiplatform
from google.cloud.aiplatform.models import ModelRegistry

PROJECT = "rumi-ac215"
REGION = "us-east4"  # the Model Registry's region (pipeline.py's REGION)
NAME = "rumi-embedder"
SERVED = "served"
CHECK = "served-check"  # --check-mark's throwaway alias
# The base model at its pinned revision, as embed, index and the API name it when unset.
BASE = {"EMBED_MODEL": "Qwen/Qwen3-Embedding-0.6B",
        "EMBED_MODEL_REVISION": "97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3",
        "MODEL_URI": "", "MODEL_VERSION": ""}  # fmt: skip
# A fine-tuned model is copied into embed's image at this path (src/embed/deploy.sh), and named
# by its training run: index and the API only compare names, they never load it.
IN_IMAGE = "/app/embed/model"
# What a model's values may look like: they are written into a workflow's environment.
RUN_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}")
MODEL_URI = re.compile(r"gs://rumi-ac215-ml/models/[a-z0-9][a-z0-9_-]{0,62}/model")


def registry() -> ModelRegistry | None:
    """rumi-embedder's versions; None before the first one is registered."""
    aiplatform.init(project=PROJECT, location=REGION)
    parents = aiplatform.Model.list(filter=f'display_name="{NAME}"')
    return ModelRegistry(parents[0].resource_name) if parents else None


def describe(models: ModelRegistry | None, version: str) -> dict:
    """The settings for one version or alias; the base model's when there is no such alias."""
    if models is None:
        if version in ("champion", SERVED):
            return BASE
        raise SystemExit(f"{NAME} has no version {version}")
    try:
        model = models.get_model(version=version)
    except NotFound:
        if version in ("champion", SERVED):
            return BASE
        raise SystemExit(f"{NAME} has no version {version}") from None
    run_id, uri = model.labels.get("run_id", ""), model.uri.rstrip("/")
    if not RUN_ID.fullmatch(run_id) or not MODEL_URI.fullmatch(uri):
        raise SystemExit(f"version {model.version_id}: unexpected run_id {run_id!r} or uri {uri!r}")
    return {"EMBED_MODEL": IN_IMAGE, "EMBED_MODEL_REVISION": run_id,
            "MODEL_URI": uri, "MODEL_VERSION": model.version_id}  # fmt: skip


def mark(models: ModelRegistry | None, version: str) -> None:
    """Move the served alias to this version, or remove it for the base model."""
    if models is None:
        if version == "base":
            return
        raise SystemExit(f"{NAME} has no version {version}")
    # An alias is on one version at most: taken off the one that has it first.
    already = False
    for info in models.list_versions():
        if SERVED in (info.version_aliases or []):
            if info.version_id == version:
                already = True
            else:
                models.remove_version_aliases([SERVED], info.version_id)
    if version != "base" and not already:
        models.add_version_aliases([SERVED], version)


def check_mark(models: ModelRegistry | None) -> None:
    """Add then remove a throwaway alias: a promotion asks this before its switch, since --mark
    failing after it would leave the database on a model nothing else names. No version: nothing
    to move."""
    versions = models.list_versions() if models else []
    if versions:
        models.add_version_aliases([CHECK], versions[0].version_id)
        models.remove_version_aliases([CHECK], versions[0].version_id)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="The served or champion embedding model (docstring)")
    which = p.add_mutually_exclusive_group()
    which.add_argument("--champion", action="store_true", help="the model register chose")
    which.add_argument("--version", help="this version of rumi-embedder")
    which.add_argument("--mark", metavar="VERSION", help="record VERSION (or base) as served")
    which.add_argument("--check-mark", action="store_true", help="fail if an alias can't be moved")
    args = p.parse_args(argv)
    models = registry()
    if args.check_mark:
        check_mark(models)
        return
    if args.mark:
        mark(models, args.mark)
        return
    version = args.version or ("champion" if args.champion else SERVED)
    for key, value in describe(models, version).items():
        print(f"{key}={value}")


if __name__ == "__main__":
    main()
