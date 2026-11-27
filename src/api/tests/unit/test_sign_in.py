"""Tests for checking sign-ins (users.get_current_user), with tokens signed by a test key.

Google's public keys are replaced by the test key's certificate, so the real checks run (the
signature, the expiry, the audience, the issuer) without the network.
"""

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import google.auth.exceptions
import pytest
import users
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi import HTTPException
from google.auth import crypt, jwt
from google.oauth2 import id_token

KEY_ID = "test-key"


@pytest.fixture(scope="module")
def key():
    """A throwaway RSA key and its self-signed certificate (PEM), as Google publishes them."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(private.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(private, hashes.SHA256())
    )
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return pem, cert.public_bytes(serialization.Encoding.PEM)


@pytest.fixture(autouse=True)
def google_keys(monkeypatch, key):
    """Google's public keys, replaced by the test certificate; sign-in required (the default)."""
    monkeypatch.setattr(id_token, "_fetch_certs", lambda request, url: {KEY_ID: key[1]})
    monkeypatch.delenv("SIGN_IN", raising=False)


def token(key, **changes) -> str:
    """A Firebase ID token for uid-1, signed by the test key, with some claims changed or removed
    (None)."""
    now = int(time.time())
    claims = {"iss": users.ISSUER, "aud": users.PROJECT, "sub": "uid-1", "email": "ada@example.com",
              "iat": now, "exp": now + 3600}  # fmt: skip
    claims.update(changes)
    claims = {name: value for name, value in claims.items() if value is not None}
    signer = crypt.RSASigner.from_string(key[0], KEY_ID)
    return jwt.encode(signer, claims).decode()


def refused(authorization: str | None) -> HTTPException:
    with pytest.raises(HTTPException) as caught:
        users.get_current_user(authorization)
    return caught.value


def test_a_valid_token_is_its_user(key):
    user = users.get_current_user(f"Bearer {token(key)}")
    assert (user.id, user.email) == ("uid-1", "ada@example.com")


def test_no_token_is_refused_unless_sign_in_is_optional(monkeypatch):
    assert refused(None).status_code == 401
    assert refused(None).headers == {"WWW-Authenticate": "Bearer"}
    monkeypatch.setenv("SIGN_IN", "optional")
    assert users.get_current_user(None) == users.DEV_USER


def test_a_token_is_checked_even_when_sign_in_is_optional(monkeypatch, key):
    monkeypatch.setenv("SIGN_IN", "optional")
    assert refused(f"Bearer {token(key, exp=int(time.time()) - 60)}").status_code == 401


def test_an_expired_token_is_refused(key):
    an_hour_ago = int(time.time()) - 3600
    assert (
        refused(f"Bearer {token(key, iat=an_hour_ago - 3600, exp=an_hour_ago)}").status_code == 401
    )


def test_a_token_for_another_project_is_refused(key):
    assert refused(f"Bearer {token(key, aud='another-project')}").status_code == 401
    other_issuer = "https://securetoken.google.com/another-project"
    assert refused(f"Bearer {token(key, iss=other_issuer)}").status_code == 401


def test_a_token_signed_by_another_key_is_refused(key, monkeypatch):
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = other.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    assert refused(f"Bearer {token((pem, key[1]))}").status_code == 401


def test_a_token_without_an_email_is_forbidden(key):
    assert refused(f"Bearer {token(key, email=None)}").status_code == 403


def test_a_header_that_is_not_a_bearer_token_is_refused(key):
    assert refused(token(key)).status_code == 401  # no "Bearer "
    assert refused("Basic dXNlcjpwYXNz").status_code == 401
    assert refused("Bearer not-a-jwt").status_code == 401


def test_keys_that_cannot_be_fetched_are_not_the_users_fault(monkeypatch, key):
    def down(request, url):
        raise google.auth.exceptions.TransportError("no network")

    monkeypatch.setattr(id_token, "_fetch_certs", down)
    with pytest.raises(google.auth.exceptions.TransportError):  # main.py makes it a 503
        users.get_current_user(f"Bearer {token(key)}")


def test_key_fetches_wait_10_s_at_most_and_come_one_at_a_time(monkeypatch, key):
    assert users.keys.keywords == {"timeout": 10}
    running, most = [], []

    def fetch(request, url):
        running.append(url)
        most.append(len(running))
        time.sleep(0.02)
        running.pop()
        return {KEY_ID: key[1]}

    monkeypatch.setattr(id_token, "_fetch_certs", fetch)
    with ThreadPoolExecutor(8) as threads:
        signed_in = list(
            threads.map(lambda _: users.get_current_user(f"Bearer {token(key)}"), range(8))
        )
    assert {user.id for user in signed_in} == {"uid-1"} and max(most) == 1
