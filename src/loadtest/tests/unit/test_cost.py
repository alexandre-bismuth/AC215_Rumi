import pytest
from cost import API, EMBED_GPU_SECONDS, Day, Prices, cost_per_user_day

PRICES = Prices(
    vcpu_second=1.0, gib_second=0.5, per_request=0.01, l4_second=2.0, cloud_sql_month=30.0
)


def test_each_part_follows_its_formula():
    day = Day(requests=10, api_seconds=4.0, embeddings=3, page_views=2, frontend_seconds=1.0,
              gemini_dollars=0.25)  # fmt: skip
    cost = cost_per_user_day(day, users=10, prices=PRICES)
    assert cost["api"] == pytest.approx(4.0 * (API.vcpu * 1.0 + API.gib * 0.5) + 10 * 0.01)
    assert cost["frontend"] == pytest.approx(1.0 * (1 * 1.0 + 0.5 * 0.5) + 2 * 0.01)
    assert cost["embed (GPU)"] == pytest.approx(3 * EMBED_GPU_SECONDS * 2.0)
    assert cost["cloud sql"] == pytest.approx(30.0 / 30 / 10)  # a day's share, split between users
    assert cost["gemini"] == 0.25
    assert cost["total"] == pytest.approx(sum(v for k, v in cost.items() if k != "total"))


def test_more_users_share_the_fixed_cost():
    day = Day(requests=0, api_seconds=0, embeddings=0, page_views=0, frontend_seconds=0)
    assert cost_per_user_day(day, 100)["cloud sql"] == pytest.approx(
        cost_per_user_day(day, 10)["cloud sql"] / 10
    )
