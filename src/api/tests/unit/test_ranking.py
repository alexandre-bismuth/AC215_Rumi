"""The hot score and the front page's order (ranking.py), without a database.

The tests named "a person would agree" are the hand check: what a reader expects of a "hot"
score, written before the weights were tuned. The weights must keep them true.
"""

from datetime import date

import ranking
from ranking import Signals, hot

FRIDAY, MONDAY = date(2026, 11, 20), date(2026, 11, 23)


# "Posts nobody liked count nothing" and "likes count, not posts" are about what the database
# counts: test_ranking_sql.py checks them there.


def test_a_thread_25_times_as_liked_counts_a_few_times_as_much():
    """A person would agree: 494 likes on Hacker News say more than 20 on Bluesky, but not 25
    times more, or one site's scale would drown every other signal (the log scale)."""
    big, small = hot(Signals(likes=494, sources=1), 0), hot(Signals(likes=20, sources=1), 0)
    assert small < big < 3 * small


def test_a_second_site_counts_more_than_more_of_the_same():
    """A person would agree: discussed on Hacker News and Bluesky beats the same likes on one."""
    assert hot(Signals(likes=40, replies=10, sources=2), 0) > hot(
        Signals(likes=40, replies=10, sources=1), 0
    )


def test_the_same_attention_counts_less_each_day():
    attention = Signals(likes=50, replies=20, sources=1)
    scores = [hot(attention, age) for age in range(7)]
    assert scores == sorted(scores, reverse=True) and scores[-1] > 0
    assert hot(attention, 1) == hot(attention, 0) / 2  # GRAVITY 1: halved after a day


def test_a_big_hacker_news_discussion_stays_on_mondays_page():
    """A person would agree: Friday's paper with a real Hacker News thread (50 points, 20
    comments) is worth seeing on Monday; one with a single Bluesky comment liked 3 times is not."""
    age = (MONDAY - FRIDAY).days
    assert hot(Signals(likes=50, replies=20, sources=1), age) >= ranking.HOT_MIN
    assert hot(Signals(likes=3, replies=0, sources=0), age) < ranking.HOT_MIN  # under ENGAGED


def test_readers_saves_count_more_than_a_strangers_like():
    """A person would agree: a Rumi reader saving it says more than a like on another site."""
    assert hot(Signals(readers=3), 0) > hot(Signals(likes=3), 0)


def test_an_announcements_type_adds_its_prior(monkeypatch):
    monkeypatch.setattr(ranking, "TYPE_PRIOR", {"release": 1.0})
    assert hot(Signals(type="release"), 0) == 1.0
    assert hot(Signals(type="statement"), 0) == 0.0


def test_an_item_from_the_future_is_as_new_as_today():
    assert hot(Signals(likes=5), -1) == hot(Signals(likes=5), 0)


def test_older_items_stay_only_while_hot_enough():
    candidates = [("today", MONDAY, 0.70), ("friday-hot", FRIDAY, 0.69), ("friday", FRIDAY, 0.80)]
    hot_of = {"friday-hot": ranking.HOT_MIN, "friday": ranking.HOT_MIN - 0.01}
    assert ranking.order(candidates, hot_of, MONDAY) == ["friday-hot", "today"]


def test_hot_moves_an_item_up_past_a_slightly_closer_one():
    candidates = [("closer", MONDAY, 0.700), ("hotter", MONDAY, 0.690)]
    assert ranking.order(candidates, {}, MONDAY) == ["closer", "hotter"]
    assert ranking.order(candidates, {"hotter": 5.0}, MONDAY) == ["hotter", "closer"]


def test_what_the_reader_dealt_with_is_left_out():
    candidates = [("saved", MONDAY, 0.7), ("new", MONDAY, 0.6)]
    assert ranking.order(candidates, {}, MONDAY, left_out={"saved"}) == ["new"]


def test_a_big_thread_days_ago_beats_a_trace_today():
    """Added after looking at the week of 11/17 to 11/23 (not part of the check written before):
    a 494-point Hacker News thread from 5 days ago beats one like and one reply today."""
    assert hot(Signals(likes=494, replies=147, sources=1), 5) > hot(Signals(likes=1, replies=1), 0)


def test_the_least_discussion_at_the_windows_oldest_age_stays():
    """HOT_MIN: ENGAGED likes on one site, WINDOW_DAYS - 1 days old (Friday's paper on Monday)
    stays on the page; one like fewer does not."""
    age = ranking.WINDOW_DAYS - 1
    least = hot(Signals(likes=ranking.ENGAGED, sources=1), age)
    assert ranking.HOT_MIN == least
    less = hot(Signals(likes=ranking.ENGAGED - 1, sources=0), age)
    hot_of = {"least": least, "less": less}
    candidates = [("least", FRIDAY, 0.6), ("less", FRIDAY, 0.7)]
    assert ranking.order(candidates, hot_of, MONDAY) == ["least"]
