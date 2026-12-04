"""Tests for the figures the paper page gets in live mode (search_client._paper_rows), on a real
Postgres.

Like test_search_sql.py, they need a database: CI starts one, and locally they are skipped unless
TEST_DATABASE_URL is set (the command is in test_search_sql.py). Everything is created in its own
schemas, dropped at the end.
"""

import os
from datetime import UTC, datetime

import psycopg
import pytest
import search as retrieval
import search_client
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")

# The columns search_client reads, as src/index creates them. figures_none has no figures table,
# like a database loaded from the example day.
SCHEMA = """
DROP SCHEMA IF EXISTS figures_test CASCADE;
DROP SCHEMA IF EXISTS figures_none CASCADE;
CREATE SCHEMA figures_test;
CREATE SCHEMA figures_none;
CREATE TABLE figures_test.items (
    item_id      text PRIMARY KEY,
    title        text NOT NULL,
    abstract     text NOT NULL,
    published_at timestamptz NOT NULL,
    details      jsonb,
    kind         text NOT NULL DEFAULT 'paper',
    source       text NOT NULL DEFAULT 'arxiv',
    url          text NOT NULL DEFAULT 'https://arxiv.org/abs/2610.00001',
    day          date NOT NULL DEFAULT '2026-10-09'
);
CREATE TABLE figures_none.items (LIKE figures_test.items INCLUDING DEFAULTS);
CREATE TABLE figures_test.figures (
    figure_id text PRIMARY KEY,
    item_id   text NOT NULL REFERENCES figures_test.items ON DELETE CASCADE,
    number    int NOT NULL,
    caption   text,
    url       text NOT NULL
);
"""


def url(number: int) -> str:
    return f"https://arxiv.org/html/2610.00001v1/x{number}.png"


@pytest.fixture
def database():
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute(SCHEMA)
        for schema in ("figures_test", "figures_none"):
            for item_id in ("arxiv:2610.00001", "arxiv:2610.00002"):
                conn.execute(
                    f"INSERT INTO {schema}.items VALUES (%s, 'A paper', 'An abstract.', %s, %s)",
                    (item_id, datetime(2026, 10, 9, tzinfo=UTC), Jsonb({"authors": ["A. Author"]})),
                )
        # Paper 1 has four figures, inserted out of order: Figure 10 comes after Figure 3, which
        # text order ("fig10" < "fig2") would get wrong. Paper 2 has none.
        for number in (10, 2, 1, 3):
            conn.execute(
                "INSERT INTO figures_test.figures VALUES (%s, 'arxiv:2610.00001', %s, %s, %s)",
                (f"arxiv:2610.00001#fig{number}", number, f"Figure {number}: a plot.", url(number)),
            )
    yield
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA figures_test CASCADE; DROP SCHEMA figures_none CASCADE")


def use_schema(monkeypatch, schema: str) -> None:
    """search.connect, pointed at one test schema only."""

    def connect() -> psycopg.Connection:
        return psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row, autocommit=True,
                               options=f"-c search_path={schema}")  # fmt: skip

    monkeypatch.setattr(retrieval, "connect", connect)


def test_each_paper_gets_its_first_three_figures_by_number(database, monkeypatch):
    use_schema(monkeypatch, "figures_test")
    rows = search_client._paper_rows(["arxiv:2610.00001", "arxiv:2610.00002"])
    figures = rows["arxiv:2610.00001"]["figures"]
    assert [f.url for f in figures] == [url(1), url(2), url(3)]
    assert figures[0].caption == "Figure 1: a plot."
    assert rows["arxiv:2610.00002"]["figures"] == []


def test_papers_read_by_id_carry_them(database, monkeypatch):
    # get_items (Saved, search) reads papers through _paper_rows, as get_item and the front page
    # do; get_item also needs chunks and profiles, which test_live_mode.py fakes.
    monkeypatch.setenv("SEARCH_MODE", "live")
    use_schema(monkeypatch, "figures_test")
    (item,) = search_client.get_items(["arxiv:2610.00001"])
    assert [f.url for f in item.figures] == [url(1), url(2), url(3)]


def test_a_row_of_another_kind_is_left_out(database, monkeypatch):
    # A post points to an item and has no page: a page that asks for one shows the others.
    monkeypatch.setenv("SEARCH_MODE", "live")
    use_schema(monkeypatch, "figures_test")
    with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as conn:
        conn.execute("INSERT INTO figures_test.items VALUES ('hn:1', 'A post', 'Text.', now(), "
                     "'{}', 'post', 'hn', 'https://news.ycombinator.com/item?id=1')")  # fmt: skip
        conn.execute("INSERT INTO figures_test.figures VALUES ('hn:1#fig1', 'hn:1', 1, NULL, 'u')")
    items = search_client.get_items(["hn:1", "arxiv:2610.00001"])
    assert [i.id for i in items] == ["arxiv:2610.00001"]


def test_a_database_without_the_figures_table_gives_no_figures(database, monkeypatch):
    use_schema(monkeypatch, "figures_none")
    rows = search_client._paper_rows(["arxiv:2610.00001"])
    assert rows["arxiv:2610.00001"]["figures"] == []
