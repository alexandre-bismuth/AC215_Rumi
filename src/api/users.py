"""Who is making the request.

The frontend sends the signed-in user's Firebase ID token in the Authorization header. This file
checks it with Google's public keys: no call to Firebase, no service account. Without a token:
- by default (Cloud Run), 401: the visitor must sign in;
- with SIGN_IN=optional (make app, CI, the tests), the built-in development user, so the app
  runs on a laptop with no setup. A token, if sent, is still checked.
Routes ask for the user through FastAPI's Depends(get_current_user).
"""

import functools
import logging
import os
import threading
from typing import Annotated

import cachecontrol
import google.auth.exceptions
import google.auth.transport.requests
import requests
from fastapi import Header, HTTPException
from google.oauth2 import id_token
from models import User

log = logging.getLogger("users")

PROJECT = "rumi-ac215"  # the Firebase project whose sign-ins are accepted (the tokens' audience)
ISSUER = f"https://securetoken.google.com/{PROJECT}"
DEV_USER = User(id="dev-user", email="dev@rumi.local")

# Fetches Google's public keys for Firebase tokens. CacheControl keeps them as long as Google's
# Cache-Control header allows (hours), instead of fetching them for every request. At most 10 s
# per fetch (google-auth waits 120 s by default), and one check at a time: a requests.Session
# isn't safe to share between threads.
keys = functools.partial(
    google.auth.transport.requests.Request(session=cachecontrol.CacheControl(requests.Session())),
    timeout=10,
)
keys_lock = threading.Lock()


def sign_in_required() -> bool:
    """Whether a request without a token is refused: always, unless SIGN_IN=optional."""
    return os.environ.get("SIGN_IN") != "optional"


def unauthorized(detail: str) -> HTTPException:
    """A 401 that tells the client to send a token (the Bearer scheme)."""
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def get_current_user(authorization: Annotated[str | None, Header()] = None) -> User:
    """The user whose Firebase ID token came with the request, or the development user."""
    if authorization is None:
        if sign_in_required():
            raise unauthorized("Sign in first")
        return DEV_USER
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise unauthorized("Send the sign-in as Authorization: Bearer <Firebase ID token>")
    try:
        # Checks the signature with Google's keys, the expiry and the audience (our project).
        with keys_lock:
            claims = id_token.verify_firebase_token(token, keys, audience=PROJECT,
                                                    clock_skew_in_seconds=10)  # fmt: skip
    except google.auth.exceptions.TransportError:
        raise  # Google's keys couldn't be fetched: a 503 (main.py), not the user's fault
    except (ValueError, google.auth.exceptions.GoogleAuthError) as error:
        log.info("sign-in refused: %s", error)  # e.g. expired; never the token itself
        raise unauthorized("Your sign-in has expired or isn't valid: sign in again") from None
    # google-auth doesn't check who issued the token: only our Firebase project may.
    if claims.get("iss") != ISSUER or not claims.get("sub"):
        raise unauthorized("This sign-in isn't from Rumi: sign in again")
    if not claims.get("email"):
        # The weekly email needs one; Google always gives it, GitHub when the account has one.
        raise HTTPException(status_code=403, detail="Your sign-in gave Rumi no email address")
    provider = claims.get("firebase", {}).get("sign_in_provider")  # Firebase's claim
    return User(id=claims["sub"], email=claims["email"], provider=provider)
