"""Tests for Rocchio's formula, which moves a profile's vector by the user's votes (ADR 0043)."""

import math

import accounts
import pytest


def test_the_liked_mean_counts_four_times_and_the_disliked_half():
    vector = accounts.moved([1.0, 0.0], liked=[0.0, 1.0], disliked=[0.6, 0.8])
    expected = [1 - 0.5 * 0.6, 4 - 0.5 * 0.8]  # q + 4·liked − 0.5·disliked
    norm = math.hypot(*expected)
    assert vector == pytest.approx([x / norm for x in expected])


def test_a_side_without_votes_adds_nothing():
    assert accounts.moved([3.0, 4.0], liked=None, disliked=None) == pytest.approx([0.6, 0.8])
    only_down = accounts.moved([1.0, 0.0], liked=None, disliked=[0.0, 1.0])
    assert only_down == pytest.approx([1 / math.hypot(1, 0.5), -0.5 / math.hypot(1, 0.5)])


def test_the_result_is_a_unit_vector():
    vector = accounts.moved([0.2, 0.9, 0.1], liked=[0.5, 0.5, 0.5], disliked=[0.1, 0.0, 0.9])
    assert math.hypot(*vector) == pytest.approx(1.0)
