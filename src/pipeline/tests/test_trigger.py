"""Which run a change starts (trigger.py)."""

import pytest
import trigger


def test_new_data_code_makes_a_new_snapshot():
    assert trigger.decide(["src/prepare_data/splits.py", "src/train/train.py"]) == []


def test_a_new_snapshot_file_trains_on_that_snapshot():
    changed = ["training-data/20261106-200.dvc", "training-data/20261210-full.dvc"]
    assert trigger.decide(changed) == ["--snapshot", "20261210-full"]  # the newest


def test_training_code_alone_trains_on_the_default_snapshot():
    assert trigger.decide(["src/train/evaluate.py"]) == ["--snapshot", trigger.SNAPSHOT]


def test_other_changes_start_nothing():
    assert trigger.decide(["src/api/main.py", "README.md"]) is None
    # The snapshot's own files are gitignored; only its .dvc pointer counts.
    assert trigger.decide(["training-data/.gitignore"]) is None


def test_docs_and_tests_start_nothing():
    changed = ["src/train/README.md", "src/train/tests/test_train.py", "src/prepare_data/README.md"]
    assert trigger.decide(changed) is None


def test_train_files_outside_its_image_start_nothing():
    # The image copies train.py and evaluate.py only: an offline script changes no model.
    assert trigger.decide(["src/train/feedback_eval.py"]) is None
    assert trigger.decide(["src/train/uv.lock"]) == ["--snapshot", trigger.SNAPSHOT]


def test_odd_snapshot_names_are_refused():
    with pytest.raises(ValueError):
        trigger.decide(["training-data/x;rm -rf.dvc"])


def test_main_prints_the_arguments(tmp_path, capsys):
    changed = tmp_path / "changed.txt"
    changed.write_text("src/train/train.py\n\n")
    trigger.main(["--changed", str(changed)])
    trigger.main(["--snapshot", "20261106-full"])
    trigger.main(["--snapshot", ""])
    changed.write_text("docs/testing.md\n")
    trigger.main(["--changed", str(changed)])
    lines = capsys.readouterr().out.splitlines()
    assert lines == [f"--snapshot {trigger.SNAPSHOT}", "--snapshot 20261106-full", "", "skip"]
