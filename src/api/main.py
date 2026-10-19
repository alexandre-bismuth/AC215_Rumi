"""The FastAPI application: creates the app and plugs in each router.

Kept minimal on purpose: each area adds its routes in its own router file
(app_routes.py here; Retrieval's search router next to it) and only one
include_router line here.

Run locally: uv run python main.py (or, reloading on every save:
uv run uvicorn main:app --reload --port 9000)
"""

import app_routes
import uvicorn
from fastapi import FastAPI

app = FastAPI(title="Rumi API")

app.include_router(app_routes.router)


if __name__ == "__main__":
    # 0.0.0.0: accept connections from outside the container, not only from inside it.
    uvicorn.run(app, host="0.0.0.0", port=9000)
