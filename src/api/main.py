"""The FastAPI application: creates the app and plugs in each router.

Kept minimal on purpose: each area adds its routes in its own router file
(app_routes.py here; the search routers next to it) and only one
include_router line here.

Run locally: uv run python main.py (or, reloading on every save:
uv run uvicorn main:app --reload --port 9000)
"""

import logging

import app_routes
import context_search
import search
import uvicorn
from fastapi import FastAPI

app = FastAPI(title="Rumi API")

app.include_router(app_routes.router)
app.include_router(search.router)
app.include_router(context_search.router)


if __name__ == "__main__":
    # Our own log lines (e.g. each search's timings), next to uvicorn's.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    # 0.0.0.0: accept connections from outside the container, not only from inside it.
    uvicorn.run(app, host="0.0.0.0", port=9000)
