"""Who is making the request.

There is no sign-in yet: every request acts as one built-in development user.
With sign-in, get_current_user will read the Firebase ID token from the request
and return that person instead. Routes ask for the user through FastAPI's
Depends(get_current_user), so they won't need to change.
"""

from models import User

DEV_USER = User(id="dev-user", email="dev@rumi.local")


def get_current_user() -> User:
    return DEV_USER
