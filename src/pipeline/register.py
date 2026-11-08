"""The register step (ADR 0026): a new model becomes the champion only if it beats the current one.

Every real model is recorded as a version of `rumi-embedder` in the Vertex AI Model Registry; the
`champion` alias moves only when the rule passes. The decision is written next to the model.
A Python component calling the Vertex AI SDK, like the course's model-deploy step.
"""

from kfp import dsl


@dsl.component(
    base_image="python:3.12-slim-bookworm",
    packages_to_install=["google-cloud-aiplatform==2.7.0"],
)
def register(
    metrics: str, model: str, run_id: str, serving_image: str, project: str, region: str
) -> str:
    import json
    from pathlib import Path

    from google.api_core.exceptions import NotFound
    from google.cloud import aiplatform

    def local(uri: str) -> Path:  # Vertex mounts the bucket at /gcs/<bucket>/
        return Path(uri.replace("gs://", "/gcs/", 1))

    def ndcg5(result: dict) -> dict:
        return result["metrics"]["ndcg@5"]

    aiplatform.init(project=project, location=region)
    result = json.loads(local(metrics).read_text())
    parents = aiplatform.Model.list(filter='display_name="rumi-embedder"')
    champion = None
    if parents:
        try:
            champion = aiplatform.Model(f"{parents[0].resource_name}@champion")
        except NotFound:  # no fine-tuned champion yet: the base model is the one to beat
            pass

    # The rule, in order (ADR 0026).
    if result.get("placeholder"):
        promoted, reason = False, "placeholder run: no real model to register"
    elif (low := ndcg5(result)["fine_tuned_minus_base"]["ci95"][0]) <= 0:
        promoted, reason = False, f"gain over base not clearly above 0 (95% interval from {low})"
    elif champion is None:
        promoted, reason = True, f"beats the base model (gain's 95% interval from {low})"
    else:
        # The champion's own metrics.json sits next to its model/ directory.
        champion_result = json.loads((local(champion.uri).parent / "metrics.json").read_text())
        ours = ndcg5(result)["fine_tuned"]["mean"]
        theirs = ndcg5(champion_result)["fine_tuned"]["mean"]
        if champion_result["data"] != result["data"]:
            promoted, reason = False, "champion scored on another snapshot: evaluate it on this one"
        elif ours < theirs:
            promoted, reason = False, f"NDCG@5 {ours} < champion's {theirs}"
        else:
            promoted, reason = True, f"NDCG@5 {ours} >= champion's {theirs}"

    decision = {"run_id": run_id, "promoted": promoted, "reason": reason, "version": None}
    if not result.get("placeholder"):
        version = aiplatform.Model.upload(
            display_name="rumi-embedder",
            parent_model=parents[0].resource_name if parents else None,
            artifact_uri=model,
            serving_container_image_uri=serving_image,  # required; we serve with embed, no endpoint
            is_default_version=promoted,
            labels={"run_id": run_id},
            description=reason,
        )
        if promoted:
            aiplatform.models.ModelRegistry(version.resource_name).add_version_aliases(
                ["champion"], version=version.version_id
            )
        decision["version"] = version.version_id
    local(model).parent.joinpath("decision.json").write_text(json.dumps(decision, indent=2))
    print(decision)
    return reason
