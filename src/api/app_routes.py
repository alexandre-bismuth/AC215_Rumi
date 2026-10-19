"""The app's own routes (the frontend calls these).

Retrieval's /search lives in its own router file, so the two never edit the
same file. Later tickets add /profile (#4), /digest (#5), /items (#6) and
/email/preview (#7) here.
"""

from typing import Annotated

from fastapi import APIRouter, Depends
from models import User
from users import get_current_user

router = APIRouter()


@router.get("/health")
def health() -> dict:
    """Liveness check. The frontend's footer calls this to show "API connected"."""
    return {"status": "ok"}


@router.get("/me")
def me(user: Annotated[User, Depends(get_current_user)]) -> User:
    """The signed-in user (the development user in MS2).

    Depends(get_current_user) makes FastAPI call get_current_user and pass its result in.
    """
    return user
