"""Tests for the /search vs /context-search comparison's own logic (no database, no Gemini)."""

import json
import math
import random

import compare_retrieval as cr
import context_search
import pytest


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def row(user, item, label):
    return {"profile_id": user, "profile_text": f"profile {user}", "item_id": item,
            "title": f"title {item}", "abstract": f"abstract {item}", "label": label}  # fmt: skip


def test_read_users_keeps_users_with_both_labels(tmp_path):
    data = tmp_path / "test.jsonl"
    write_rows(data, [row("u1", "a", 1), row("u1", "b", 0),  # both labels: kept
                      row("u2", "a", 1), row("u2", "c", 1),  # no 👎: dropped
                      row("u3", "d", 0), row("u3", "d", 1), row("u3", "e", 0)])  # fmt: skip
    users = cr.read_users(str(data), pool=2, seed=0)
    assert [u["profile_id"] for u in users] == ["u1", "u3"]
    assert users[1]["papers"]["d"]["label"] == 1  # a paper rated twice keeps its last label


def test_read_users_cuts_a_large_pool_and_keeps_both_labels(tmp_path):
    data = tmp_path / "test.jsonl"
    # One 👍 among 200 papers: the cut must not drop it.
    write_rows(data, [row("u1", f"p{i:03d}", int(i == 137)) for i in range(200)])
    for seed in range(20):
        (user,) = cr.read_users(str(data), pool=10, seed=seed)
        assert len(user["papers"]) == 10
        assert user["papers"]["p137"]["label"] == 1
        assert all(p["rated"] for p in user["papers"].values())


def test_read_users_fills_a_small_pool_with_unrated_papers_as_dislikes(tmp_path):
    data = tmp_path / "test.jsonl"
    others = [row("u2", f"q{i}", i % 2) for i in range(20)]  # papers u1 never rated
    write_rows(data, [row("u1", "a", 1), row("u1", "b", 0), row("u2", "a", 0), *others])
    user = next(u for u in cr.read_users(str(data), pool=8, seed=0) if u["profile_id"] == "u1")
    assert len(user["papers"]) == 8
    assert {"a", "b"} <= set(user["papers"])  # all of u1's own papers
    added = [p for i, p in user["papers"].items() if i not in ("a", "b")]
    assert all(not p["rated"] and p["label"] == 0 for p in added)  # 👎, even if u2 liked them


def test_read_users_pools_are_nested(tmp_path):
    data = tmp_path / "test.jsonl"
    rows = [row(f"u{u}", f"p{(u * 7 + i) % 90}", int(i < 3)) for u in range(5) for i in range(12)]
    write_rows(data, rows)
    for small, large in ((5, 10), (10, 40), (40, 80)):
        by_user = {u["profile_id"]: set(u["papers"]) for u in cr.read_users(str(data), large, 3)}
        for user in cr.read_users(str(data), small, 3):
            assert set(user["papers"]) <= by_user[user["profile_id"]]


def test_ndcg():
    labels = {"a": 1, "b": 0, "c": 1}
    assert cr.ndcg(["a", "c", "b"], labels, 5) == 1.0
    worst = (1 / math.log2(3) + 1 / math.log2(4)) / (1 + 1 / math.log2(3))
    assert math.isclose(cr.ndcg(["b", "a", "c"], labels, 5), worst)
    # Papers not returned earn nothing: returning only "a" finds half of what it could.
    assert math.isclose(cr.ndcg(["a"], labels, 5), 1 / (1 + 1 / math.log2(3)))
    assert cr.ndcg([], labels, 5) == 0.0


def test_random_ndcg_is_between_worst_and_best():
    labels = {"a": 1, "b": 0, "c": 0, "d": 0}
    value = cr.random_ndcg(labels, 5, random.Random(0))
    assert cr.ndcg(["b", "c", "d", "a"], labels, 5) < value < 1.0


def test_gemini_cost():
    answer = context_search.Answer(
        model="m", results=[], trace=[], turns=2, papers_opened=0, sections_read=0,
        input_tokens=1_000_000, cached_tokens=400_000, output_tokens=1_000,
        thinking_tokens=9_000, seconds=1.0,
    )  # fmt: skip
    # 600k uncached at 0.75, 400k cached at 0.075, 10k output at 3.75 (per 1M tokens)
    assert math.isclose(cr.gemini_cost(answer), 0.45 + 0.03 + 0.0375)


def test_summary_and_percentile():
    values = [0.0, 1.0, 1.0, 1.0]
    resamples = [[0, 1, 2, 3]] * 10
    assert cr.summary(values, resamples) == {"mean": 0.75, "ci95": [0.75, 0.75]}
    assert cr.percentile(list(range(1, 101)), 95) == 95
    assert cr.percentile([3.0], 95) == 3.0


def previous_run(tmp_path, **changes):
    """An earlier output with one user's /context-search record."""
    record = {"profile_id": "u1", "candidates": 2, "likes": 1,
              "context_search": {"ranked": ["a"], "seconds": 9.0, "cost": 0.02}}  # fmt: skip
    run = {"pool": 112, "seed": 42, "llm_model": "gemini-x", "per_user": [record]}
    path = tmp_path / "previous.json"
    path.write_text(json.dumps(run | changes))
    return str(path)


def test_reuse_keeps_context_search_and_reruns_search(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-x")
    args = cr.parse_args(["--data", "d", "--out", "o", "--reuse", previous_run(tmp_path)])
    reused = cr.reusable(args.reuse, args)

    class Hit:
        item_id = "b"

    monkeypatch.setattr(cr.search, "search", lambda q, limit: [Hit()])

    def no_gemini(*args, **kwargs):
        raise AssertionError("Gemini was called")

    monkeypatch.setattr(cr.context_search, "context_search", no_gemini)
    user = {"profile_id": "u1", "profile": "p",
            "papers": {"a": {"label": 1, "rated": True}, "b": {"label": 0, "rated": True}}}  # fmt: skip
    record = cr.run_user(user, reused["u1"])
    assert record["search"]["ranked"] == ["b"]  # rerun
    assert record["context_search"]["ranked"] == ["a"]  # kept


def test_reuse_refuses_a_run_with_other_candidates_or_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-x")
    for change in ({"seed": 7}, {"pool": 50}, {"llm_model": "gemini-y"}):
        args = cr.parse_args(
            ["--data", "d", "--out", "o", "--reuse", previous_run(tmp_path, **change)]
        )
        with pytest.raises(SystemExit, match="can't reuse"):
            cr.reusable(args.reuse, args)


def test_score_reports_rated_only_and_survives_context_search_failing(monkeypatch):
    user = {"profile_id": "u1", "papers": {
        "a": {"label": 1, "rated": True}, "b": {"label": 0, "rated": True},
        "x": {"label": 0, "rated": False}}}  # fmt: skip
    record = {"search": {"ranked": ["x", "a", "b"], "seconds": 0.2},
              "context_search": {"ranked": ["a"], "seconds": 9.0, "cost": 0.02,
                                 "input_tokens": 1000}}  # fmt: skip
    result = cr.score([user], [record], seed=0)
    # The unrated paper first costs /search a 👎 in the main score, and nothing once removed.
    assert result["metrics"]["ndcg@5"]["search"]["mean"] < 1.0
    assert result["metrics"]["ndcg@5_rated_only"]["search"]["mean"] == 1.0
    assert result["metrics"]["ndcg@5"]["context_search"]["mean"] == 1.0

    # Rated papers that /search ranks past the digest's length don't count, rated only or not.
    deep = record | {"search": {"ranked": [*"x" * cr.CONTEXT_LIMIT, "a", "b"], "seconds": 0.2}}
    result = cr.score([user], [deep], seed=0)
    assert result["metrics"]["ndcg@5_rated_only"]["search"]["mean"] == 0.0

    failed = record | {"context_search": None}
    result = cr.score([user], [failed], seed=0)
    assert result["users_failed"] == 1
    assert set(result["metrics"]["ndcg@5"]) == {"random", "search"}
    assert "context_search" not in result


def test_grep_search_runs_with_the_other_systems_and_gets_its_own_gains(monkeypatch):
    class Hit:
        item_id = "b"

    class GrepAnswer:
        results, seconds, turns, greps, papers_read = ["a"], 5.0, 3, 2, 4
        input_tokens, cached_tokens, output_tokens, thinking_tokens = 2000, 0, 100, 50

    monkeypatch.setattr(cr.search, "search", lambda q, limit: [Hit()])
    monkeypatch.setattr(cr.grep_search, "grep_search", lambda q, limit: GrepAnswer())
    user = {"profile_id": "u1", "profile": "p",
            "papers": {"a": {"label": 1, "rated": True}, "b": {"label": 0, "rated": True}}}  # fmt: skip
    record = cr.run_user(user, systems=("search", "grep_search"))
    assert "context_search" not in record  # not asked for
    assert record["grep_search"]["ranked"] == ["a"]
    assert (record["grep_search"]["greps"], record["grep_search"]["papers_read"]) == (2, 4)

    record["context_search"] = {"ranked": ["b"], "seconds": 9.0, "cost": 0.4, "input_tokens": 9}
    systems = ("search", "context_search", "grep_search")
    result = cr.score([user], [record], seed=0, systems=systems)
    gains = {k for k in result["metrics"]["ndcg@5"] if "_minus_" in k}
    assert gains == {"context_search_minus_search", "grep_search_minus_search",
                     "grep_search_minus_context_search"}  # fmt: skip
    assert result["metrics"]["ndcg@5"]["grep_search_minus_context_search"]["mean"] == 1.0
    assert result["grep_search"]["cost_per_request"]["mean"] == round(cr.gemini_cost(GrepAnswer), 4)

    # /context-search answering no one (10,000 papers never fit) leaves grep scored on everyone.
    result = cr.score([user], [record | {"context_search": None}], seed=0, systems=systems)
    assert result["users"] == 1 and "context_search" not in result["metrics"]["ndcg@5"]


def test_reuse_never_reruns_context_search_on_other_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-x")
    args = cr.parse_args(["--data", "d", "--out", "o", "--reuse", previous_run(tmp_path)])
    reused = cr.reusable(args.reuse, args)
    monkeypatch.setattr(cr.search, "search", lambda q, limit: [])
    user = {"profile_id": "u1", "profile": "p",
            "papers": {"a": {"label": 1, "rated": True}, "c": {"label": 1, "rated": True}}}  # fmt: skip
    with pytest.raises(SystemExit, match="other candidates"):
        cr.run_user(user, reused["u1"])
