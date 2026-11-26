"""Tests for the routes with sign-in: required (as on Cloud Run) or optional (as in make app).

Token checking itself is tested in tests/unit/test_sign_in.py; here it is replaced by a fake that
accepts "token-ada" and "token-grace".
"""

import importlib

import google.auth.exceptions
import main
import pytest
from fastapi.testclient import TestClient
from google.oauth2 import id_token
from main import app

client = TestClient(app)
pytestmark = pytest.mark.usefixtures("fake_accounts", "fake_home")
PEOPLE = {
    "token-ada": ("uid-ada", "ada@example.com"),
    "token-grace": ("uid-grace", "grace@example.com"),
}


@pytest.fixture(autouse=True)
def fake_tokens(monkeypatch):
    """Sign-in required; the two tokens above are valid, any other is refused."""
    monkeypatch.delenv("SIGN_IN", raising=False)

    def verify(token, request, audience, clock_skew_in_seconds):
        if token not in PEOPLE:
            raise ValueError("Token expired")
        uid, email = PEOPLE[token]
        return {"iss": "https://securetoken.google.com/rumi-ac215", "sub": uid, "email": email,
                "firebase": {"sign_in_provider": "github.com"}}  # fmt: skip

    monkeypatch.setattr(id_token, "verify_firebase_token", verify)


def signed_in(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def test_health_says_whether_sign_in_is_required(monkeypatch, database_up):
    assert client.get("/health").json() == {"status": "ok", "sign_in": "required"}
    monkeypatch.setenv("SIGN_IN", "optional")
    assert client.get("/health").json() == {"status": "ok", "sign_in": "optional"}


@pytest.mark.parametrize("path", ["/me", "/profile", "/digest", "/items/arxiv:2506.05176",
                                  "/email/preview"])  # fmt: skip
def test_every_user_route_needs_a_sign_in(path):
    response = client.get(path)
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert (
        client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "up"}).status_code
        == 401
    )


@pytest.mark.parametrize("path", ["/search", "/context-search"])
def test_the_searches_need_a_sign_in_too(path):
    # Each runs on the GPU or calls Gemini: never for someone who hasn't signed in.
    assert client.post(path, json={"q": "long contexts"}).status_code == 401


def test_the_docs_are_only_where_sign_in_is_optional(monkeypatch):
    # The app is made when main.py is imported: import it again under each setting.
    try:
        assert TestClient(importlib.reload(main).app).get("/openapi.json").status_code == 404
        monkeypatch.setenv("SIGN_IN", "optional")
        assert TestClient(importlib.reload(main).app).get("/docs").status_code == 200
    finally:
        importlib.reload(main)


def test_the_api_refuses_to_start_on_cloud_run_with_sign_in_optional(monkeypatch):
    monkeypatch.setenv("SIGN_IN", "optional")
    monkeypatch.setenv("K_SERVICE", "api")  # set by Cloud Run
    with pytest.raises(RuntimeError, match="Cloud Run"), TestClient(app):
        pass


def test_an_expired_sign_in_is_refused():
    assert client.get("/me", headers=signed_in("token-old")).status_code == 401


def test_each_signed_in_user_has_their_own_profile_and_votes(fake_accounts):
    ada, grace = signed_in("token-ada"), signed_in("token-grace")
    assert client.get("/me", headers=ada).json() == {
        "id": "uid-ada", "email": "ada@example.com", "provider": "github.com",
    }  # fmt: skip
    client.post("/profile", json={"interests": "retrieval"}, headers=ada)
    assert client.get("/profile", headers=ada).json()["interests"] == "retrieval"
    assert client.get("/profile", headers=grace).status_code == 404
    client.post("/feedback", json={"item_id": "arxiv:2506.05176", "vote": "up"}, headers=grace)
    assert fake_accounts == {("uid-grace", "arxiv:2506.05176"): "up"}
    assert client.get("/items/arxiv:2506.05176", headers=ada).json()["vote"] is None


def test_google_keys_out_of_reach_is_a_503(monkeypatch):
    def down(token, request, audience, clock_skew_in_seconds):
        raise google.auth.exceptions.TransportError("no network")

    monkeypatch.setattr(id_token, "verify_firebase_token", down)
    assert client.get("/me", headers=signed_in("token-ada")).status_code == 503
