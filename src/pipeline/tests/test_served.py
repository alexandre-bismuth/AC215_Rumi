"""served.py: which model is served and which is the champion, with the Registry replaced by fakes."""

from types import SimpleNamespace

import pytest
import served
from google.api_core.exceptions import NotFound


def version(number: str, aliases=(), run_id="20261126-022243-685d42f"):
    return SimpleNamespace(
        version_id=number,
        version_aliases=list(aliases),
        labels={"run_id": run_id},
        uri=f"gs://rumi-ac215-ml/models/{run_id}/model/",
    )


class FakeRegistry:
    """rumi-embedder's versions, by number, each with its aliases."""

    def __init__(self, *versions):
        self.versions = {v.version_id: v for v in versions}

    def get_model(self, version):
        for v in self.versions.values():
            if version == v.version_id or version in v.version_aliases:
                return v
        raise NotFound(version)

    def list_versions(self):
        return list(self.versions.values())

    def add_version_aliases(self, new_aliases, version):
        self.versions[version].version_aliases += new_aliases

    def remove_version_aliases(self, target_aliases, version):
        v = self.versions[version]
        v.version_aliases = [a for a in v.version_aliases if a not in target_aliases]


@pytest.fixture
def registry(monkeypatch):
    """Sets the Registry the script sees (None: no version registered yet)."""

    def use(models):
        monkeypatch.setattr(served, "registry", lambda: models)
        return models

    return use


def output(capsys, *argv) -> dict:
    served.main(list(argv))
    return dict(line.split("=", 1) for line in capsys.readouterr().out.splitlines())


def test_no_alias_means_the_base_model(registry, capsys):
    registry(FakeRegistry(version("3")))
    assert output(capsys) == served.BASE
    assert output(capsys, "--champion") == served.BASE


def test_no_registry_yet_means_the_base_model(registry, capsys):
    registry(None)
    assert output(capsys) == served.BASE


def test_a_fine_tuned_model_is_named_by_its_run(registry, capsys):
    registry(FakeRegistry(version("3", ["champion"])))
    assert output(capsys, "--champion") == {
        "EMBED_MODEL": "/app/embed/model",
        "EMBED_MODEL_REVISION": "20261126-022243-685d42f",
        "MODEL_URI": "gs://rumi-ac215-ml/models/20261126-022243-685d42f/model",
        "MODEL_VERSION": "3",
    }
    assert output(capsys) == served.BASE  # promoted, not yet served


def test_a_version_by_number_for_a_dry_run(registry, capsys):
    registry(FakeRegistry(version("2", run_id="20261107-190003-42c3ecd-cap64")))
    assert (
        output(capsys, "--version", "2")["EMBED_MODEL_REVISION"] == "20261107-190003-42c3ecd-cap64"
    )
    with pytest.raises(SystemExit, match="no version 9"):
        served.main(["--version", "9"])


def test_unexpected_values_never_reach_the_workflow(registry):
    # Printed into $GITHUB_ENV: a newline or a quote in a label would add a variable.
    registry(FakeRegistry(version("3", ["champion"], run_id="x\nEVIL=1")))
    with pytest.raises(SystemExit, match="unexpected run_id"):
        served.main(["--champion"])


def test_mark_moves_the_alias(registry, capsys):
    models = registry(FakeRegistry(version("2", ["served"]), version("3", ["champion"])))
    served.main(["--mark", "3"])
    assert models.versions["2"].version_aliases == []
    assert models.versions["3"].version_aliases == ["champion", "served"]
    assert output(capsys)["MODEL_VERSION"] == "3"


def test_mark_base_removes_the_alias(registry, capsys):
    models = registry(FakeRegistry(version("3", ["served"])))
    served.main(["--mark", "base"])
    assert models.versions["3"].version_aliases == []
    assert output(capsys) == served.BASE


def test_mark_again_changes_nothing(registry):
    models = registry(FakeRegistry(version("3", ["served"])))
    served.main(["--mark", "3"])
    assert models.versions["3"].version_aliases == ["served"]


def test_check_mark_writes_and_leaves_nothing(registry):
    models = registry(FakeRegistry(version("3", ["champion"])))
    served.main(["--check-mark"])
    assert models.versions["3"].version_aliases == ["champion"]
    registry(None)
    served.main(["--check-mark"])  # no version yet: nothing to move


def test_check_mark_fails_when_the_alias_cannot_be_written(registry):
    models = registry(FakeRegistry(version("3")))
    models.add_version_aliases = lambda *a: (_ for _ in ()).throw(PermissionError("denied"))
    with pytest.raises(PermissionError):
        served.main(["--check-mark"])
