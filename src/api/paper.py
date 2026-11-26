"""The paper page's related papers.

A paper's vector is the average of its chunks' vectors, already in the index, so this needs no call
to embed. Related papers are the same day's papers whose vectors are closest (cosine). Tried on the
example day (11/26), this matched papers better than comparing with each chunk.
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

# The example day's papers whose licence keeps their text out have the same placeholder chunks,
# which would make them all alike: they are left out.
SQL = """
WITH papers AS (
    SELECT c.item_id, i.day, i.title, avg(c.embedding) AS vector
    FROM chunks c JOIN items i USING (item_id)
    WHERE c.text NOT LIKE 'The text of this paper is not included in the example data%%'
    GROUP BY c.item_id, i.day, i.title
)
SELECT other.item_id AS id, other.title, (1 - (other.vector <=> this.vector))::float AS score
FROM papers this JOIN papers other ON other.day = this.day AND other.item_id <> this.item_id
WHERE this.item_id = %s
ORDER BY other.vector <=> this.vector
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
            rows = conn.execute(SQL, (item_id, LIMIT)).fetchall()
    except psycopg.errors.UndefinedTable:  # a database without the index (mock mode)
        return []
    return [Related(**row) for row in rows if row["score"] >= MIN_SCORE]
