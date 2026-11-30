"""The register step's rule, run locally with the Vertex AI SDK replaced by fakes."""

import json
from typing import ClassVar

import pytest
from google.api_core.exceptions import NotFound
from google.cloud import aiplatform
from register import register


def ndcg5(gain_low: float, fine_tuned: float) -> dict:
    return {
        "ndcg@5": {
            "fine_tuned": {"mean": fine_tuned},
            "fine_tuned_minus_base": {"mean": 0.05, "ci95": [gain_low, 0.1]},
        }
    }


def metrics(gain_low: float, fine_tuned: float, data: str = "snap/", val=(0.5, 0.9)):
    """evaluate's metrics.json: test (the top-level "metrics") decides; val is only reported."""
    return {
        "data": data,
        "metrics": ndcg5(gain_low, fine_tuned),
        "splits": {"val": {"all": {"metrics": ndcg5(*val)}}},
    }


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


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Writes a run's metrics.json, runs the step, returns its decision. With `champion`, there
    is a champion, and with `champion_result` its metrics.json."""
    monkeypatch.setattr(aiplatform, "init", lambda **kwargs: None)
    monkeypatch.setattr(aiplatform, "Model", FakeModel)
    FakeModel.uploads = []

    def run(result, champion_result=None, champion=False):
        FakeModel.champion = None
        if champion or champion_result:
            (tmp_path / "old").mkdir()
            FakeModel.champion = str(tmp_path / "old" / "model")
        if champion_result:
            (tmp_path / "old" / "metrics.json").write_text(json.dumps(champion_result))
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
    # Default version and champion alias move together, in the upload itself.
    upload = FakeModel.uploads[0]
    assert upload["is_default_version"] and upload["version_aliases"] == ["champion"]


def test_gain_that_could_be_noise_is_recorded_not_promoted(run):
    decision = run(metrics(gain_low=-0.01, fine_tuned=0.40))
    assert not decision["promoted"] and "not clearly above 0" in decision["reason"]
    upload = FakeModel.uploads[0]
    assert not upload["is_default_version"] and upload["version_aliases"] is None


def test_decides_on_test_not_val(run):
    # Version 3's case: a clear gain on val can't promote a model whose test gain could be noise.
    decision = run(metrics(gain_low=-0.0053, fine_tuned=0.88, val=(0.002, 0.88)))
    assert not decision["promoted"]
    assert FakeModel.uploads[0]["description"] == decision["reason"]


def test_must_beat_the_champion(run):
    assert run(metrics(0.01, 0.40), champion_result=metrics(0.01, 0.42))["promoted"] is False


def test_a_tie_keeps_the_champion(run):
    assert run(metrics(0.01, 0.42), champion_result=metrics(0.01, 0.42))["promoted"] is False


def test_champion_on_another_snapshot_blocks_promotion(run):
    decision = run(metrics(0.01, 0.45), champion_result=metrics(0.01, 0.42, data="other/"))
    assert not decision["promoted"] and "evaluate it" in decision["reason"]


def test_champion_without_metrics_file_blocks_promotion_but_is_recorded(run):
    decision = run(metrics(0.01, 0.45), champion=True)
    assert not decision["promoted"] and decision["version"] == "2"
    assert len(FakeModel.uploads) == 1


def test_beats_the_champion_is_promoted(run):
    assert run(metrics(0.01, 0.45), champion_result=metrics(0.01, 0.42))["promoted"] is True
