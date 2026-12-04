"""The FastAPI application: creates the app and plugs in each router.

Kept minimal on purpose: each area adds its routes in its own router file
(app_routes.py here; the search routers next to it) and only one
include_router line here.

Run locally: uv run python main.py (or, reloading on every save:
uv run uvicorn main:app --reload --port 9000)
"""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import accounts
import app_routes
import chat
import connect
import context_search
import google.auth.exceptions
import home
import httpx
import invites
import me
import onboarding
import paper
import psycopg
import search
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from google.genai import errors as genai_errors
from users import sign_in_required

log = logging.getLogger("api")
# httpx logs every request's URL at INFO: links users add, their repositories' paths, their
# Slack channels' names. Only its warnings.
logging.getLogger("httpx").setLevel(logging.WARNING)

TABLES_LOCK = 215_001  # the advisory lock held while tables are made: a number no other lock uses
tables_ready = False  # whether create_tables() has worked since the API started


def create_tables() -> None:
    """Every module's tables, made if they don't exist, by one API copy at a time: two making the
    same table at once would clash. Without a database it only logs; the first request that then
    finds a table missing tries again (tables_missing)."""
    global tables_ready
    try:
        with search.connect() as conn, conn.transaction():  # the lock ends with the transaction
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (TABLES_LOCK,))
            accounts.create_tables()
            me.create_columns()  # the preferences, on users
            onboarding.create_tables()  # topics and sources (they reference users)
            home.create_tables()
            paper.create_tables()
            chat.create_tables()
            invites.create_tables()
    except (search.Unavailable, psycopg.Error) as error:
        log.warning("tables not created: %s", error)
        return
    tables_ready = True


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs once when the API starts, before it serves: creates the tables. Without a database the
    API starts anyway; the routes that need one answer 503 while it is down."""
    if os.environ.get("K_SERVICE") and not sign_in_required():  # K_SERVICE: set by Cloud Run
        raise RuntimeError("SIGN_IN=optional on Cloud Run would let anyone in as the dev user")
    create_tables()
    yield


# /docs and /openapi.json list every route and its fields: only where sign-in is optional.
openapi_url = None if sign_in_required() else "/openapi.json"
app = FastAPI(title="Rumi API", lifespan=lifespan, openapi_url=openapi_url)

app.include_router(app_routes.router)
app.include_router(search.router)
app.include_router(context_search.router)
app.include_router(home.router)
app.include_router(me.router)
app.include_router(onboarding.router)
app.include_router(connect.router)  # GitHub, Notion and Slack (OAuth)
app.include_router(chat.router)
app.include_router(paper.router)
app.include_router(invites.router)


def unavailable(request: Request, error: Exception) -> JSONResponse:
    """A service the request needs is down or not set up: a 503. Our own errors say what is
    missing; the others are only logged, as their text can name hosts, accounts or SQL."""
    if isinstance(error, search.Unavailable):
        return JSONResponse(status_code=503, content={"detail": f"Service unavailable: {error}"})
    # Gemini's error text could quote the request: only its code is logged.
    text = f"{error.code} {error.status}" if isinstance(error, genai_errors.APIError) else error
    log.warning("503 on %s: %s: %s", request.url.path, type(error).__name__, text)
    detail = "Service unavailable: try again in a minute"
    return JSONResponse(status_code=503, content={"detail": detail})


def tables_missing(request: Request, error: Exception) -> JSONResponse:
    """A table or column doesn't exist: the startup couldn't make them (the database was down).
    They are made now, so this request answers 503 and the next one works."""
    if not tables_ready:
        create_tables()
    return unavailable(request, error)


# The embed service (httpx), Google's keys (google.auth), the database (psycopg; also when no
# pooled connection frees up in time) and Gemini.
for error in (search.Unavailable, httpx.HTTPError, google.auth.exceptions.GoogleAuthError,
              psycopg.OperationalError, psycopg.InterfaceError, genai_errors.APIError):  # fmt: skip
    app.add_exception_handler(error, unavailable)
for error in (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn):
    app.add_exception_handler(error, tables_missing)


if __name__ == "__main__":
    # Our own log lines (e.g. each search's timings), next to uvicorn's.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # The local embed service (make app without the GPU key): say so again once the app is up.
    if search.EMBED_URL.startswith("http://"):
        print((Path(__file__).parent / "cpu_embed_banner.txt").read_text())
    # 0.0.0.0: accept connections from outside the container, not only from inside it. Cloud Run
    # says which port in $PORT.
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "9000")))
