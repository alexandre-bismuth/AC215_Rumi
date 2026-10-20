"""Shared test setup. pytest loads this file automatically."""

import pytest


@pytest.fixture(autouse=True)
def mock_mode(monkeypatch):
    """Mock mode by default, whatever the shell has (.env may set SEARCH_MODE=live);
    test_live_mode.py switches to live itself."""
    monkeypatch.setenv("SEARCH_MODE", "mock")
