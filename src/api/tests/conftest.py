"""Shared test setup. pytest loads this file automatically."""

from types import SimpleNamespace

import accounts
import home
import pytest
import search


@pytest.fixture(autouse=True)
def mock_mode(monkeypatch):
    """Mock mode by default, whatever the shell has (.env may set SEARCH_MODE=live);
    test_live_mode.py switches to live itself. Sign-in optional, as in make app, so requests
    without a token act as the development user, who is the admin (invites.py); the sign-in tests
    require it themselves."""
    monkeypatch.setenv("SEARCH_MODE", "mock")
    monkeypatch.setenv("SIGN_IN", "optional")
    monkeypatch.setenv("ADMIN_UIDS", "dev-user")  # as docker-compose.yml: the admin locally


@pytest.fixture
def fake_accounts(monkeypatch):
    """accounts.py's functions on dicts instead of Postgres, so route tests need no database
    (test_accounts.py tests the real ones). Returns the votes, by (user id, paper id)."""
    profiles, votes, vectors = {}, {}, {}

    def save_profile(user, profile):
        profiles[user.id] = profile
        return profile

    def save_vote(user, vote):
        votes[user.id, vote.item_id] = vote.vote

    def get_votes(user_id, item_ids):
        return {i: votes[user_id, i] for i in item_ids if (user_id, i) in votes}

    def delete_vote(user_id, item_id):
        votes.pop((user_id, item_id), None)

    def store_vector(user_id, interests, vector):
        vectors[user_id, interests] = vector

    monkeypatch.setattr(accounts, "save_profile", save_profile)
    monkeypatch.setattr(accounts, "get_profile", profiles.get)
    monkeypatch.setattr(accounts, "save_vote", save_vote)
    monkeypatch.setattr(accounts, "get_votes", get_votes)
    monkeypatch.setattr(accounts, "delete_vote", delete_vote)
    monkeypatch.setattr(accounts, "stored_vector", lambda *key: vectors.get(key))
    monkeypatch.setattr(accounts, "store_vector", store_vector)
    monkeypatch.setattr(accounts, "with_votes", lambda user_id, vector: None)  # no votes counted
    return votes


class AnsweringDatabase:
    """A database connection that answers /health's SELECT 1."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql):
        return self


@pytest.fixture
def database_up(monkeypatch):
    """search.connect() answers, so /health says ok without a real database."""
    monkeypatch.setattr(search, "connect", AnsweringDatabase)


@pytest.fixture
def fake_home(monkeypatch):
    """home.py's database functions on dicts instead of Postgres, and no Gemini, so route tests
    need neither (test_home_sql.py tests the real ones). Returns the dicts: written texts by paper,
    saved papers by user (newest first), topics followed by user, each paper's topic ids, the ids a
    paper search finds, papers outside the front page's window, and the call writing each paper's texts."""
    data = SimpleNamespace(texts={}, saved={}, follows={}, on={}, matches=[], older=set(),
                           claims={}, failures={})  # fmt: skip

    def save_paper(user, item_id):
        if item_id not in data.saved.setdefault(user.id, []):
            data.saved[user.id].insert(0, item_id)

    def claim(item_ids, owner):
        free = [i for i in item_ids if i not in data.claims]
        data.claims.update(dict.fromkeys(free, owner))
        return free

    def release(owner):
        data.claims = {i: o for i, o in data.claims.items() if o != owner}

    def topics_on(item_ids, topics):
        return {i: [t for t in topics if t.id in data.on.get(i, [])] for i in item_ids}

    monkeypatch.delenv("SUGGEST_MODEL", raising=False)
    monkeypatch.setattr(
        home, "texts", lambda ids: {i: data.texts[i][:2] for i in ids if i in data.texts}
    )
    monkeypatch.setattr(home, "store_texts",
                        lambda rows, model: data.texts.update({r[0]: r[1:] for r in rows}))  # fmt: skip
    monkeypatch.setattr(home, "announcement_texts", lambda ids: {
        i: data.texts[i][2] for i in ids if len(data.texts.get(i, ())) == 3})  # fmt: skip
    monkeypatch.setattr(home, "store_announcement_texts",
                        lambda rows, model: data.texts.update({r[0]: r[1:] for r in rows}))  # fmt: skip
    monkeypatch.setattr(home, "failed", lambda ids: {
        i for i in ids if data.failures.get(i, 0) >= home.TEXT_TRIES})  # fmt: skip
    monkeypatch.setattr(home, "record_failure", lambda ids: data.failures.update(
        {i: data.failures.get(i, 0) + 1 for i in ids}))  # fmt: skip
    monkeypatch.setattr(home, "claim", claim)
    monkeypatch.setattr(home, "release", release)
    monkeypatch.setattr(home, "saved_ids", lambda user_id, ids=None: [
        i for i in data.saved.get(user_id, []) if ids is None or i in ids])  # fmt: skip
    monkeypatch.setattr(home, "save_paper", save_paper)
    monkeypatch.setattr(home, "unsave_paper",
                        lambda user_id, item_id: data.saved.get(user_id, []).remove(item_id))  # fmt: skip
    monkeypatch.setattr(home, "followed_topics", lambda user_id: data.follows.get(user_id, []))
    monkeypatch.setattr(home, "topics_on", topics_on)
    monkeypatch.setattr(home, "matching_ids", lambda q: data.matches)
    monkeypatch.setattr(home, "in_window", lambda ids: [i for i in ids if i not in data.older])
    return data
