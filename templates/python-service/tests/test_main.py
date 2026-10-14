from datetime import date

import main


def test_a_run_writes_a_manifest(tmp_path, monkeypatch):
    monkeypatch.setenv("RUMI_DATA_DIR", str(tmp_path))
    main.run_day(date(2026, 10, 9))
    assert len(list(tmp_path.glob("manifests/my_step/*.json"))) == 1
