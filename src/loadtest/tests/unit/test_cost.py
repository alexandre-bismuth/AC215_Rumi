import math

import pytest
from cost import (
    API,
    EMBED_IDLE_MINUTES,
    EMBED_START_SECONDS,
    Day,
    Prices,
    cost_per_user_day,
    embed_hours,
    embed_second,
)

PRICES = Prices(
    vcpu_second=1.0, gib_second=0.5, per_request=0.01, instance_vcpu_second=0.25,
    instance_gib_second=0.125, l4_second=2.0, cloud_sql_month=30.0,
)  # fmt: skip


def test_each_part_follows_its_formula():
    day = Day(requests=10, api_seconds=4.0, embeddings=3, page_views=2, frontend_seconds=1.0,
              gemini_dollars=0.25)  # fmt: skip
    cost = cost_per_user_day(day, users=10, prices=PRICES)
    assert cost["api"] == pytest.approx(4.0 * (API.vcpu * 1.0 + API.gib * 0.5) + 10 * 0.01)
    assert cost["frontend"] == pytest.approx(1.0 * (1 * 1.0 + 0.5 * 0.5) + 2 * 0.01)
    assert embed_second(PRICES) == pytest.approx(2.0 + 4 * 0.25 + 16 * 0.125)  # L4, 4 vCPU, 16 GiB
    assert cost["embed (searches)"] == pytest.approx(embed_hours(30) * 3600 * 5.0 / 10)
    assert cost["embed (daily run)"] == pytest.approx(
        ((10 + EMBED_IDLE_MINUTES) * 60 + EMBED_START_SECONDS) * 5.0 / 10
    )
    assert cost["cloud sql"] == pytest.approx(30.0 / 30 / 10)  # a day's share, split between users
    assert cost["gemini"] == 0.25
    assert cost["total"] == pytest.approx(sum(v for k, v in cost.items() if k != "total"))


def test_more_users_share_the_fixed_cost():
    day = Day(requests=0, api_seconds=0, embeddings=0, page_views=0, frontend_seconds=0)
    assert cost_per_user_day(day, 100)["cloud sql"] == pytest.approx(
        cost_per_user_day(day, 10)["cloud sql"] / 10
    )


def test_embed_list_price_is_about_a_dollar_an_hour():
    assert embed_second() * 3600 == pytest.approx(1.0465, abs=0.0001)


def test_rare_searches_each_keep_the_instance_up_for_the_idle_time():
    # 2 searches a day: nearly always far apart, so each one starts the instance and keeps it up
    # for the idle minutes, plus its cold start.
    hours = embed_hours(2, active_hours=24)
    alone = 2 * (EMBED_IDLE_MINUTES / 60 + EMBED_START_SECONDS / 3600)
    assert hours == pytest.approx(alone, rel=0.03)


def test_frequent_searches_keep_it_up_all_the_active_hours():
    assert embed_hours(10_000, active_hours=24) == pytest.approx(24, rel=1e-6)
    assert embed_hours(10_000, active_hours=8) == pytest.approx(8, rel=1e-6)
    assert embed_hours(0) == 0.0


def test_instance_time_follows_random_arrivals():
    # 100 users x 2 searches over 24 h: 8.33 an hour, up 1 - e^(-8.33/6) of the time.
    rate = 200 / 24
    expected = 24 * (1 - math.exp(-rate / 6)) + 200 * math.exp(-rate / 6) * 45 / 3600
    assert embed_hours(200) == pytest.approx(expected)
    assert 18 < embed_hours(200) < 19


def test_more_users_cost_less_each_until_the_instance_is_always_up():
    day = Day(requests=0, api_seconds=0, embeddings=2, page_views=0, frontend_seconds=0)
    per_user = {u: cost_per_user_day(day, u)["embed (searches)"] for u in (10, 100, 1000, 10000)}
    assert per_user[10] > per_user[100] > per_user[1000] > per_user[10000]
    # Past ~1,000 users the instance is up all day: the bill stays ~$25, split between more people.
    assert per_user[1000] * 1000 == pytest.approx(per_user[10000] * 10000, rel=0.01)
