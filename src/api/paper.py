"""The paper page's related papers.

A paper's vector is the average of its chunks' vectors, stored by index (item_vectors) and kept
after its chunks are deleted, so this needs no call to embed. Related papers are the same day's
papers whose vectors are closest (cosine). Tried on the example day (11/26), this matched papers
better than comparing with each chunk.
"""

from typing import Annotated

import psycopg
import search
from fastapi import APIRouter, Depends
from models import User
from pydantic import BaseModel
from users import get_current_user

router = APIRouter()

LIMIT = 3
# Below this, papers looked unrelated (4 papers of the example day, 11/26).
MIN_SCORE = 0.45

# The vectors of the model the API embeds with. The example day's papers whose licence keeps their
# text out count too: only their text was replaced, their chunks keep their real vectors.
SQL = """
SELECT other.item_id AS id, i.title, (1 - (other.embedding <=> this.embedding))::float AS score
FROM item_vectors this
JOIN item_vectors other
  ON other.model = this.model AND other.day = this.day AND other.item_id <> this.item_id
JOIN items i ON i.item_id = other.item_id
WHERE this.item_id = %s AND this.model = %s
ORDER BY other.embedding <=> this.embedding
LIMIT %s
"""


class Related(BaseModel):
    id: str
    title: str


@router.get("/items/{item_id}/related")
def related(item_id: str, user: Annotated[User, Depends(get_current_user)]) -> list[Related]:
    """The same day's papers closest to this one; none for a paper outside the index."""
    try:
        with search.connect() as conn:
            rows = conn.execute(SQL, (item_id, search.EMBED_MODEL, LIMIT)).fetchall()
    except psycopg.errors.UndefinedTable:  # a database without the index (mock mode)
        return []
    return [Related(**row) for row in rows if row["score"] >= MIN_SCORE]
