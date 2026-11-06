"""The register step's rule (ADR 0026), run locally with the Vertex AI SDK replaced by fakes."""

import json
from typing import ClassVar

import pytest
from google.api_core.exceptions import NotFound
from google.cloud import aiplatform
from register import register


def metrics(gain_low: float, fine_tuned: float, data: str = "snap/", placeholder: bool = False):
    result = {
        "data": data,
        "metrics": {
            "ndcg@5": {
                "fine_tuned": {"mean": fine_tuned},
                "fine_tuned_minus_base": {"mean": 0.05, "ci95": [gain_low, 0.1]},
            }
        },
    }
    if placeholder:
        result["placeholder"] = True
    return result


class FakeModel:
    """The registry: the champion's model path (None: no champion yet) and the uploads it got."""

    champion = None
    uploads: ClassVar[list] = []

    def __init__(self, name):
        if FakeModel.champion is None:
            raise NotFound("no champion")
        self.uri = FakeModel.champion

    @classmethod
    def list(cls, filter):
        return [type("Parent", (), {"resource_name": "models/1"})()] if cls.champion else []

    @classmethod
    def upload(cls, **kwargs):
        cls.uploads.append(kwargs)
        return type("Version", (), {"resource_name": "models/1@2", "version_id": "2"})()


class FakeRegistry:
    aliases: ClassVar[list] = []

    def __init__(self, name):
        pass

    def add_version_aliases(self, aliases, version):
        FakeRegistry.aliases.append((aliases, version))


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Writes a run's metrics.json (and a champion's, if given), runs the step, returns its decision."""
    monkeypatch.setattr(aiplatform, "init", lambda **kwargs: None)
    monkeypatch.setattr(aiplatform, "Model", FakeModel)
    monkeypatch.setattr(aiplatform.models, "ModelRegistry", FakeRegistry)
    FakeModel.uploads, FakeRegistry.aliases = [], []

    def run(result, champion_result=None):
        FakeModel.champion = None
        if champion_result:
            (tmp_path / "old").mkdir()
            (tmp_path / "old" / "metrics.json").write_text(json.dumps(champion_result))
            FakeModel.champion = str(tmp_path / "old" / "model")
        (tmp_path / "new").mkdir()
        (tmp_path / "new" / "metrics.json").write_text(json.dumps(result))
        register.python_func(
            metrics=str(tmp_path / "new" / "metrics.json"),
            model=str(tmp_path / "new" / "model"),
            run_id="run1",
            serving_image="embed:test",
            project="p",
            region="r",
        )
        return json.loads((tmp_path / "new" / "decision.json").read_text())

    return run


def test_beats_base_with_no_champion_is_promoted(run):
    decision = run(metrics(gain_low=0.01, fine_tuned=0.40))
    assert decision["promoted"] and decision["version"] == "2"
    assert FakeRegistry.aliases == [(["champion"], "2")]


def test_gain_that_could_be_noise_is_recorded_not_promoted(run):
    decision = run(metrics(gain_low=-0.01, fine_tuned=0.40))
    assert not decision["promoted"] and "not clearly above 0" in decision["reason"]
    assert len(FakeModel.uploads) == 1 and not FakeRegistry.aliases


def test_placeholder_is_not_registered(run):
    decision = run(metrics(gain_low=0.01, fine_tuned=0.40, placeholder=True))
    assert not decision["promoted"] and decision["version"] is None
    assert not FakeModel.uploads


def test_must_match_or_beat_the_champion(run):
    assert run(metrics(0.01, 0.40), champion_result=metrics(0.01, 0.42))["promoted"] is False


def test_champion_on_another_snapshot_blocks_promotion(run):
    decision = run(metrics(0.01, 0.45), champion_result=metrics(0.01, 0.42, data="other/"))
    assert not decision["promoted"] and "another snapshot" in decision["reason"]


def test_beats_the_champion_is_promoted(run):
    assert run(metrics(0.01, 0.45), champion_result=metrics(0.01, 0.42))["promoted"] is True
