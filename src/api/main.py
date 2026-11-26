"""The FastAPI application: creates the app and plugs in each router.

Kept minimal on purpose: each area adds its routes in its own router file
(app_routes.py here; the search routers next to it) and only one
include_router line here.

Run locally: uv run python main.py (or, reloading on every save:
uv run uvicorn main:app --reload --port 9000)
"""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

import accounts
import app_routes
import chat
import context_search
import google.auth.exceptions
import home
import httpx
import me
import onboarding
import paper
import psycopg
import search
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the API starts, before it serves: creates the accounts tables. Without a
    database the API starts anyway; the routes that need one answer 503 while it is down."""
    try:
        accounts.create_tables()
        me.create_columns()  # the preferences, on users
        onboarding.create_tables()  # topics and sources (they reference users)
        home.create_tables()
        chat.create_tables()
    except (search.Unavailable, psycopg.Error) as error:
        log.warning("accounts tables not created: %s", error)
    yield


app = FastAPI(title="Rumi API", lifespan=lifespan)

app.include_router(app_routes.router)
app.include_router(search.router)
app.include_router(context_search.router)
app.include_router(home.router)
app.include_router(me.router)
app.include_router(onboarding.router)
app.include_router(chat.router)
app.include_router(paper.router)


def unavailable(request: Request, error: Exception) -> JSONResponse:
    """A service the request needs is down or not set up: say which, with a 503."""
    return JSONResponse(status_code=503, content={"detail": f"Service unavailable: {error}"})


def email_taken(request: Request, error: Exception) -> JSONResponse:
    """The signed-in account's email belongs to another account (accounts.EmailTaken)."""
    detail = "This email address already belongs to another Rumi account"
    return JSONResponse(status_code=409, content={"detail": detail})


# The embed service or Gemini (httpx), their keys (google.auth), the database (psycopg).
for error in (search.Unavailable, httpx.HTTPError, google.auth.exceptions.GoogleAuthError,
              psycopg.OperationalError):  # fmt: skip
    app.add_exception_handler(error, unavailable)
app.add_exception_handler(accounts.EmailTaken, email_taken)


if __name__ == "__main__":
    # Our own log lines (e.g. each search's timings), next to uvicorn's.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # The local embed service (make app without the GPU key): say so again once the app is up.
    if search.EMBED_URL.startswith("http://"):
        print((Path(__file__).parent / "cpu_embed_banner.txt").read_text())
    # 0.0.0.0: accept connections from outside the container, not only from inside it.
    uvicorn.run(app, host="0.0.0.0", port=9000)
