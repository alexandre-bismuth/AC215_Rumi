"""Shared test setup. pytest loads this file automatically."""

import accounts
import pytest


@pytest.fixture(autouse=True)
def mock_mode(monkeypatch):
    """Mock mode by default, whatever the shell has (.env may set SEARCH_MODE=live);
    test_live_mode.py switches to live itself. Sign-in optional, as in make app, so requests
    without a token act as the development user; the sign-in tests require it themselves."""
    monkeypatch.setenv("SEARCH_MODE", "mock")
    monkeypatch.setenv("SIGN_IN", "optional")


@pytest.fixture
def fake_accounts(monkeypatch):
    """accounts.py's functions on dicts instead of Postgres, so route tests need no database
    (test_accounts.py tests the real ones). Returns the votes, by (user id, paper id)."""
    profiles, votes = {}, {}

    def save_profile(user, profile):
        profiles[user.id] = profile
        return profile

    def save_vote(user, vote):
        votes[user.id, vote.item_id] = vote.vote

    def get_votes(user_id, item_ids):
        return {i: votes[user_id, i] for i in item_ids if (user_id, i) in votes}

    monkeypatch.setattr(accounts, "save_profile", save_profile)
    monkeypatch.setattr(accounts, "get_profile", profiles.get)
    monkeypatch.setattr(accounts, "save_vote", save_vote)
    monkeypatch.setattr(accounts, "get_votes", get_votes)
    return votes
