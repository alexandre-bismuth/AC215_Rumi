"""How the front page ranks items over several days: which day is today, which days it covers, and
each item's "hot" score. Every weight and threshold is a setting here, in one place.

- **Today** is the newest edition that has papers. arXiv announces nothing on Friday and Saturday
  evenings, so Saturday's and Sunday's editions have none, and once labs' announcements load, a
  day can hold only those: today must not become such a day. One definition, TODAY, which
  /search and /context-search use too.
- **The window:** the front page covers the newest edition and the WINDOW_DAYS - 1 before it, and
  nothing older: the database keeps passages and vectors only for those (its memory is small).
  On Monday that is Friday's, the weekend's and Monday's; on Saturday, Friday's papers and
  Saturday's announcements.
- **Hot** is how much an item matters now, the same for every reader: the likes and replies of the
  posts about it (Hacker News, Bluesky) and the number of sources they come from, Rumi's own saves
  and 👍, all on a log scale, divided by a power of its age, counted from its edition (a
  cross-listed paper's publication date can be months old). Likes, not posts: summary feeds post
  a lot and are liked little. Without the posts tables (mock mode, CI, the example day) every
  item's posts count zero.
- **The order:** today's items, and older ones only while their hot reaches HOT_MIN, each scored by
  its relevance to the reader times (1 + HOT_BOOST * hot).

No reader data exists yet to fit these weights on: each is a choice, said so where it is set, and
`python ranking.py` prints what they do to a given day's page (below).

Run as a script: the top of the page for a day and a profile, and the day's top by hot.
    uv run python ranking.py --day 2026-11-23 --profile "I study retrieval for long contexts."
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

# The editions the front page covers: the newest and the 3 before. Alexandre, 12/03: "a bit more
# than 24 hours of saved news", "4 days is a good limit". A hard limit too: only these editions
# keep their passages in the database, so no query here reads an older item's chunks.
WINDOW_DAYS = 4
# An edition ends at 8:00 am Eastern on its day, when the daily run starts (rumi_common.days):
# what a reader saved or voted on before the newest edition ended was on an earlier front page.
EDITION_END = time(8)
EASTERN = ZoneInfo("America/New_York")

# The hot score's weights, on log(1 + count). All choices: likes and replies weigh the same, as
# Hacker News ranks by points and its comments follow them; one more site counts as much as e
# (2.7) times the likes; Rumi's own saves and 👍 count twice as much, since its readers are the
# audience.
LIKES = 1.0  # a post's likes: Hacker News points, Bluesky likes
REPLIES = 1.0  # its comments or replies
SOURCES = 1.0  # per site whose posts about the item reached ENGAGED likes and replies
# Measured on a week of 2,487 papers (11/17 to 11/23): of 177 (paper, site) pairs with posts, 96
# had no like or reply and 9 reached 5. At 2, a single like and reply made a "site", and such
# papers outranked a 494-point Hacker News thread.
ENGAGED = 5
SAVES = 2.0  # Rumi's readers who saved it
UPVOTES = 2.0  # Rumi's readers who gave it 👍 ("More like this")
# An announcement's type, as Gemini wrote it with its texts (item_texts.type), added to its score:
# for example {"release": 1.0}. Empty: no reader data says how much a type matters.
TYPE_PRIOR: dict[str, float] = {}
# Decay: the score is divided by (1 + age in days) ** GRAVITY, as Hacker News divides by a power
# of hours. 1 halves it after a day and quarters it after three (Friday's item on Monday).
GRAVITY = 1.0

# The front page: an item older than today stays only with this much hot: the least that counts as
# a discussion (ENGAGED likes on one site) at the window's oldest age, Friday's paper on Monday:
# (ln 6 + 1) / 4. On the week above, 1 (about 20 likes on one site, chosen for a 7-day window)
# kept none of Friday's papers on Monday; the best had 6 likes and a reply.
HOT_MIN = 0.7
# Once on the page, an item's relevance is multiplied by 1 + HOT_BOOST * hot. A choice: a hot of 2
# is worth a 10% closer passage. Barely tested: few older items reach a page on that week.
HOT_BOOST = 0.05


def today_sql(as_of: str = "NULL") -> str:
    """Today in SQL: the newest edition that has papers, else the newest edition, on or before
    as_of (a SQL date; NULL for none). The newest first, by the index on items.day."""
    until = f"coalesce({as_of}::date, 'infinity')"
    return (f"coalesce((SELECT day FROM items WHERE kind = 'paper' AND day <= {until} "
            f"ORDER BY day DESC LIMIT 1), (SELECT max(day) FROM items WHERE day <= {until}))")  # fmt: skip


TODAY = today_sql()  # what /search, /context-search and the front page call today

# Today, the newest edition and the window's days with items, newest first, on or before as_of.
# The newest edition is the newest day anything was loaded for: a Saturday may have posts only.
NEWEST_SQL = "(SELECT max(day) FROM {table} WHERE day <= coalesce(%(as_of)s::date, 'infinity'))"
DAYS_SQL = f"""
WITH newest AS (SELECT greatest({{newest}}) AS day)
SELECT {today_sql("%(as_of)s")} AS today, newest.day AS newest,
       ARRAY(SELECT DISTINCT day FROM items
             WHERE day BETWEEN newest.day - %(back)s AND newest.day
             ORDER BY day DESC) AS days
FROM newest
"""

# Each item's likes and replies over the posts about it, and how many sources reached ENGAGED.
ATTENTION_SQL = """
SELECT item_id, sum(likes)::int AS likes, sum(replies)::int AS replies,
       count(*) FILTER (WHERE likes + replies >= %(engaged)s)::int AS sources
FROM (SELECT l.dst_item AS item_id, p.source,
             sum(coalesce((p.details ->> 'points')::int, 0)) AS likes,
             sum(coalesce((p.details ->> 'comments')::int, 0)) AS replies
      FROM (SELECT DISTINCT src_item, dst_item FROM item_links WHERE dst_item = ANY(%(ids)s)) l
      JOIN posts p ON p.post_id = l.src_item  -- once per post, whatever its relations
      WHERE p.day <= coalesce(%(as_of)s::date, 'infinity')
      GROUP BY 1, 2) AS per_source
GROUP BY item_id
"""
# How many readers saved each item, and gave it 👍, by then (counts, never who).
READERS_SQL = """
SELECT item_id, count(*)::int AS saves, 0 AS upvotes FROM saved
WHERE item_id = ANY(%(ids)s) AND saved_at::date <= coalesce(%(as_of)s::date, 'infinity')
GROUP BY item_id
UNION ALL
SELECT item_id, 0, count(*)::int FROM feedback
WHERE vote = 'up' AND item_id = ANY(%(ids)s)
  AND voted_at::date <= coalesce(%(as_of)s::date, 'infinity')
GROUP BY item_id
"""
# Announcements' types (home.py writes them with their texts).
TYPES_SQL = "SELECT item_id, type FROM item_texts WHERE item_id = ANY(%(ids)s) AND type IS NOT NULL"
# The window's items that anything above counts, with their day: those whose hot can be above 0.
SIGNALLED_SQL = """
SELECT item_id, day FROM items
WHERE day = ANY(%(days)s) AND item_id IN ({sources})
"""


@dataclass
class Signals:
    """What an item's hot score counts."""

    likes: int = 0
    replies: int = 0
    sources: int = 0
    saves: int = 0
    upvotes: int = 0
    type: str | None = None  # an announcement's, once it has one

    def raw(self) -> float:
        """The score before decay."""
        return (LIKES * math.log1p(self.likes) + REPLIES * math.log1p(self.replies)
                + SOURCES * self.sources + SAVES * math.log1p(self.saves)
                + UPVOTES * math.log1p(self.upvotes) + TYPE_PRIOR.get(self.type or "", 0.0))  # fmt: skip


def hot(signals: Signals, age_days: int) -> float:
    """The hot score of an item this many days after its edition."""
    return signals.raw() / (1 + max(age_days, 0)) ** GRAVITY


@dataclass
class Days:
    """Today, the newest edition, and the days the front page covers, newest first."""

    today: date | None
    newest: date | None
    window: list[date]


def days(conn, as_of: date | None = None) -> Days:
    """The front page's days, as on as_of (None: now)."""
    tables = ["items", "posts"] if _exists(conn, "posts") else ["items"]
    newest = ", ".join(NEWEST_SQL.format(table=t) for t in tables)
    sql = DAYS_SQL.replace("{newest}", newest)
    row = conn.execute(sql, {"as_of": as_of, "back": WINDOW_DAYS - 1}).fetchone()
    return Days(row["today"], row["newest"], row["days"])


def _exists(conn, table: str) -> bool:
    return conn.execute("SELECT to_regclass(%s) AS name", (table,)).fetchone()["name"] is not None


def signals(conn, item_ids: list[str], as_of: date | None = None) -> dict[str, Signals]:
    """What each item's hot score counts, by id; items with nothing to count are left out."""
    found: dict[str, Signals] = {}
    params = {"ids": item_ids, "as_of": as_of, "engaged": ENGAGED}
    if _exists(conn, "posts") and _exists(conn, "item_links"):  # made by load_posts
        for row in conn.execute(ATTENTION_SQL, params):
            found[row["item_id"]] = Signals(row["likes"], row["replies"], row["sources"])
    for row in conn.execute(READERS_SQL, params):
        s = found.setdefault(row["item_id"], Signals())
        s.saves += row["saves"]
        s.upvotes += row["upvotes"]
    if TYPE_PRIOR:
        for row in conn.execute(TYPES_SQL, params):
            found.setdefault(row["item_id"], Signals()).type = row["type"]
    return found


def edition_end(day: date) -> datetime:
    """When an edition ended: 8:00 am Eastern on its day."""
    return datetime.combine(day, EDITION_END, EASTERN)


def window_hot(conn, as_of: date | None = None) -> tuple[Days, dict[str, tuple[date, float]]]:
    """The front page's days, as on as_of (None: now), and each window item that anything counts,
    with its edition and hot score as on the newest edition (id: (edition, hot)). An item without
    any is at 0."""
    window = days(conn, as_of)
    sources = ["SELECT item_id FROM saved", "SELECT item_id FROM feedback WHERE vote = 'up'"]
    if _exists(conn, "posts") and _exists(conn, "item_links"):
        sources.append("SELECT dst_item FROM item_links")
    if TYPE_PRIOR:
        sources.append("SELECT item_id FROM item_texts WHERE type IS NOT NULL")
    rows = conn.execute(SIGNALLED_SQL.format(sources=" UNION ".join(sources)),
                        {"days": window.window}).fetchall()  # fmt: skip
    counted = signals(conn, [r["item_id"] for r in rows], as_of)
    return window, {r["item_id"]: (r["day"], hot(counted[r["item_id"]], (window.newest - r["day"]).days))
                    for r in rows if r["item_id"] in counted}  # fmt: skip


def top(conn, limit: int, as_of: date | None = None) -> list[tuple[str, float]]:
    """The window's items with the highest hot score, highest first, without those at 0: "Must
    see"'s candidates. (id, hot) pairs. Those under HOT_MIN have a trace of attention (a like or
    two), not a discussion."""
    _, found = window_hot(conn, as_of)
    ranked = sorted(((i, h) for i, (_, h) in found.items() if h > 0), key=lambda p: (-p[1], p[0]))
    return ranked[:limit]


def order(candidates: list[tuple[str, date | None, float | None]], hot_of: dict[str, float],
          today: date | None, left_out: set[str] = frozenset()) -> list[str]:  # fmt: skip
    """The front page's order: candidates are (id, edition, relevance), best relevance first.
    Left out: left_out (what the reader dealt with), and items older than today whose hot is under
    HOT_MIN. Without relevance (mock mode) the order is kept."""
    kept = [(i, day, rel) for i, day, rel in candidates if i not in left_out
            and (day is None or today is None or day >= today or hot_of.get(i, 0) >= HOT_MIN)]  # fmt: skip
    if any(rel is None for _, _, rel in kept):
        return [i for i, _, _ in kept]
    # Stable: equal scores keep the relevance order.
    kept.sort(key=lambda c: -c[2] * (1 + HOT_BOOST * hot_of.get(c[0], 0.0)))
    return [i for i, _, _ in kept]


def main() -> None:  # pragma: no cover - the harness, run by hand
    """Print the front page for a profile as on a day, and that day's top items by hot."""
    import argparse

    import search
    import search_client

    p = argparse.ArgumentParser(description=main.__doc__)
    p.add_argument("--day", type=date.fromisoformat, help="as on this edition (default: newest)")
    p.add_argument("--profile", help="a research description; without it only the top by hot")
    p.add_argument("--top", type=int, default=10)
    args = p.parse_args()
    with search.connect() as conn:
        window = days(conn, args.day)
        print(f"today {window.today}, newest {window.newest}, window:",
              ", ".join(map(str, window.window)), "\n")  # fmt: skip
        best = top(conn, args.top, args.day)
        counted = signals(conn, [i for i, _ in best], args.day)
        titles = {r["item_id"]: (r["title"], r["day"]) for r in conn.execute(
            "SELECT item_id, title, day FROM items WHERE item_id = ANY(%s)", ([i for i, _ in best],))}  # fmt: skip
    print(f"Top {args.top} by hot:")
    for rank, (i, h) in enumerate(best, 1):
        title, day = titles[i]
        print(f"{rank:2}. {h:5.2f} {day} {i} {counted[i]}\n    {title[:100]}")
    if args.profile:
        print("\nFront page:")
        _, found = search_client.front(args.profile, as_of=args.day)
        for rank, (item, rel, h) in enumerate(found, 1):
            print(f"{rank:2}. rel {rel:.3f} hot {h:4.2f} {item.day} {item.id} {item.title[:80]}")


if __name__ == "__main__":
    main()
