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
    users = cr.read_users(str(data), max_candidates=112, seed=0)
    assert [u["profile_id"] for u in users] == ["u1", "u3"]
    assert users[1]["papers"]["d"]["label"] == 1  # a paper rated twice keeps its last label


def test_read_users_caps_candidates_and_keeps_both_labels(tmp_path):
    data = tmp_path / "test.jsonl"
    # One 👍 among 200 papers: the cap must not drop it.
    write_rows(data, [row("u1", f"p{i:03d}", int(i == 137)) for i in range(200)])
    for seed in range(20):
        (user,) = cr.read_users(str(data), max_candidates=10, seed=seed)
        assert len(user["papers"]) == 10
        assert user["papers"]["p137"]["label"] == 1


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
    run = {"max_candidates": 112, "seed": 42, "llm_model": "gemini-x", "per_user": [record]}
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
            "papers": {"a": {"label": 1}, "b": {"label": 0}}}  # fmt: skip
    record = cr.run_user(user, reused["u1"])
    assert record["search"]["ranked"] == ["b"]  # rerun
    assert record["context_search"]["ranked"] == ["a"]  # kept


def test_reuse_refuses_a_run_with_other_candidates_or_llm(tmp_path, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "gemini-x")
    for change in ({"seed": 7}, {"max_candidates": 50}, {"llm_model": "gemini-y"}):
        args = cr.parse_args(
            ["--data", "d", "--out", "o", "--reuse", previous_run(tmp_path, **change)]
        )
        with pytest.raises(SystemExit, match="can't reuse"):
            cr.reusable(args.reuse, args)
