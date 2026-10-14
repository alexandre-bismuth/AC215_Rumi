import pytest


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    # Every test gets its own empty data folder.
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    return tmp_path
