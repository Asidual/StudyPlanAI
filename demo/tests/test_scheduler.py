"""Tests for the scheduler arithmetic (spec 6). Exhaustive over N = 1..60; no model involved."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import INPUTS  # noqa: E402
from core.context import PlanInputs  # noqa: E402
from core.roles.scheduler import (  # noqa: E402
    build_skeleton, days_per_module, fallback_day, module_bounds, review_days, split_outcomes,
)


def mod(i, minutes, n_outcomes, title=None):
    return {"id": f"m{i}", "title": title or f"Module {i}", "prerequisites": [], "estimated_minutes": minutes,
            "key_terms": [], "outcomes": [f"m{i} outcome {j}" for j in range(1, n_outcomes + 1)]}


def curriculum(*mods):
    return {"overview": "o", "modules": list(mods)}


# --- review_days / module_bounds -------------------------------------------

@pytest.mark.parametrize("n, expected", [
    (1, []), (2, [2]), (3, [3]), (7, [7]), (9, [9]), (10, [7, 10]), (13, [7, 13]),
    (14, [7, 14]), (15, [7, 15]), (16, [7, 14, 16]), (21, [7, 14, 21]), (60, [7, 14, 21, 28, 35, 42, 49, 56, 60]),
])
def test_review_days(n, expected):
    assert review_days(n) == expected


@pytest.mark.parametrize("n, expected", [(1, (1, 1)), (2, (1, 1)), (3, (2, 2)), (4, (3, 3)), (7, (3, 6)), (10, (3, 6)), (60, (3, 6))])
def test_module_bounds(n, expected):
    assert module_bounds(n) == expected


# --- days_per_module ---------------------------------------------------------

def test_days_per_module_each_gets_one_then_proportional():
    assert days_per_module([120, 100, 100, 160], 8) == [2, 2, 2, 2]
    assert days_per_module([300, 100], 8) == [6, 2]
    assert days_per_module([100, 100, 100], 3) == [1, 1, 1]


def test_days_per_module_largest_remainder_ties_go_to_earlier_module():
    assert days_per_module([100, 100, 100], 5) == [2, 2, 1]


def test_days_per_module_zero_estimates_split_evenly():
    assert days_per_module([0, 0], 5) == [3, 2]


def test_days_per_module_rejects_more_modules_than_days():
    with pytest.raises(ValueError):
        days_per_module([1, 1, 1], 2)


# --- split_outcomes ----------------------------------------------------------

def test_split_outcomes_consecutive_chunks_when_enough_outcomes():
    assert split_outcomes(["a", "b", "c"], 2) == [("study", ["a"]), ("study", ["b", "c"])]
    assert split_outcomes(["a", "b", "c", "d", "e"], 2) == [("study", ["a", "b"]), ("study", ["c", "d", "e"])]
    assert split_outcomes(["a", "b"], 2) == [("study", ["a"]), ("study", ["b"])]


def test_split_outcomes_practice_days_when_fewer_outcomes_than_days():
    assert split_outcomes(["a"], 3) == [("study", ["a"]), ("practice", []), ("practice", [])]


# --- build_skeleton ----------------------------------------------------------

def test_skeleton_for_the_reference_case():
    cur = curriculum(mod(1, 120, 3), mod(2, 100, 2), mod(3, 100, 2), mod(4, 160, 2))
    sk = build_skeleton(INPUTS, cur)
    assert sk["total_days"] == 10 and sk["minutes_per_day"] == 60 and sk["review_days"] == [7, 10]
    kinds = [d["kind"] for d in sk["days"]]
    assert kinds == ["study"] * 6 + ["review"] + ["study"] * 2 + ["review"]
    assert [d["module_ids"] for d in sk["days"]] == [
        ["m1"], ["m1"], ["m2"], ["m2"], ["m3"], ["m3"], ["m1", "m2", "m3"], ["m4"], ["m4"], ["m1", "m2", "m3", "m4"]]
    assert sk["days"][0]["outcomes"] == ["m1 outcome 1"]
    assert sk["days"][1]["outcomes"] == ["m1 outcome 2", "m1 outcome 3"]
    assert sk["days"][6]["outcomes"] == [] and sk["days"][9]["outcomes"] == []
    assert [d["day"] for d in sk["days"]] == list(range(1, 11))


def test_skeleton_single_day_plan():
    sk = build_skeleton(PlanInputs("T", 1, 30, "beginner", "English"), curriculum(mod(1, 30, 2)))
    assert [(d["day"], d["kind"], d["module_ids"]) for d in sk["days"]] == [(1, "study", ["m1"])]
    assert sk["review_days"] == []


def test_skeleton_two_day_plan_ends_with_review():
    sk = build_skeleton(PlanInputs("T", 2, 30, "beginner", "English"), curriculum(mod(1, 30, 2)))
    assert [(d["kind"], d["module_ids"]) for d in sk["days"]] == [("study", ["m1"]), ("review", ["m1"])]


@pytest.mark.parametrize("n", range(1, 61))
@pytest.mark.parametrize("shape", ["equal", "skewed", "few_outcomes"])
def test_skeleton_has_exactly_n_days_for_every_n(n, shape):
    _, max_modules = module_bounds(n)
    if shape == "equal":
        mods = [mod(i, 100, 4) for i in range(1, max_modules + 1)]
    elif shape == "skewed":
        mods = [mod(i, 10 * i * i, 3) for i in range(1, max_modules + 1)]
    else:
        mods = [mod(i, 50, 1) for i in range(1, max_modules + 1)]
    inputs = PlanInputs("T", n, 45, "beginner", "English")
    sk = build_skeleton(inputs, curriculum(*mods))
    days = sk["days"]
    assert len(days) == n
    assert [d["day"] for d in days] == list(range(1, n + 1))
    assert [d["day"] for d in days if d["kind"] == "review"] == review_days(n)
    # every outcome is covered exactly once, and every module has at least one study/practice day
    covered = [o for d in days if d["kind"] != "review" for o in d["outcomes"]]
    assert sorted(covered) == sorted(o for m in mods for o in m["outcomes"])
    for m in mods:
        assert any(d["kind"] != "review" and d["module_ids"] == [m["id"]] for d in days)
    # study/practice days appear in module order
    order = [d["module_ids"][0] for d in days if d["kind"] != "review"]
    assert order == sorted(order, key=lambda s: int(s[1:]))
    # the last day is a review day covering every module (unless the plan is a single day)
    if n >= 2:
        assert days[-1]["kind"] == "review" and days[-1]["module_ids"] == [m["id"] for m in mods]
    # deterministic
    assert build_skeleton(inputs, curriculum(*mods)) == sk


# --- fallback_day ------------------------------------------------------------

def test_fallback_titles():
    cur = curriculum(mod(1, 60, 2, "Linear regression"), mod(2, 60, 2, "Trees"))
    study = {"day": 2, "kind": "study", "module_ids": ["m1"], "outcomes": ["Fit a line", "Read coefficients"]}
    assert fallback_day(study, cur) == {"title": "Linear regression: Fit a line", "goal": "Fit a line; Read coefficients",
                                        "prerequisites": "Days 1-1"}
    practice = {"day": 1, "kind": "practice", "module_ids": ["m2"], "outcomes": []}
    assert fallback_day(practice, cur) == {"title": "Trees: practice", "goal": "Consolidate Trees with exercises",
                                           "prerequisites": "none"}
    review = {"day": 5, "kind": "review", "module_ids": ["m1", "m2"], "outcomes": []}
    assert fallback_day(review, cur) == {"title": "Review: Linear regression, Trees",
                                         "goal": "Integrate and review what was learned so far", "prerequisites": "Days 1-4"}
