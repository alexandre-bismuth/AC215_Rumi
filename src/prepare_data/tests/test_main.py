from pathlib import Path

import main
import pytest


def test_gcs_paths_become_vertex_mount_paths():
    out = main.local("gs://rumi-ac215-ml/training-data/20261106-200/")
    assert out == Path("/gcs/rumi-ac215-ml/training-data/20261106-200")


def test_local_paths_are_unchanged(tmp_path):
    assert main.local(str(tmp_path)) == tmp_path


def test_out_is_required():
    with pytest.raises(SystemExit):
        main.parse_args([])


def test_inputs_default_to_the_bucket():
    args = main.parse_args(["--out", "snapshot"])
    assert args.ratings == "gs://rumi-ac215-ml/scholar_inbox/raw/rated_papers.csv"
    assert args.cache == "gs://rumi-ac215-ml/scholar_inbox/cache/"
    assert args.sample is None
