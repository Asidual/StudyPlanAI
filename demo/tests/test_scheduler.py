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


# --- titles (model half) -----------------------------------------------------

from conftest import CURRICULUM_REPLY, titles_reply  # noqa: E402
from core.context import ArtifactError  # noqa: E402
from core.roles.curriculum import validate_curriculum  # noqa: E402
from core.roles.scheduler import (  # noqa: E402
    apply_titles, parse_title_entries, schedule_days, titles_num_ctx, validate_schedule,
)


@pytest.fixture
def cur(make_ctx):
    import copy
    return validate_curriculum(copy.deepcopy(CURRICULUM_REPLY), make_ctx())


def test_parse_title_entries_filters_bad_entries():
    reply = {"days": [
        {"day": 1, "title": " One ", "goal": "g", "prerequisites": ""},
        {"day": 1, "title": "dup"}, {"day": 0, "title": "zero"}, {"day": 11, "title": "late"},
        {"day": True, "title": "bool"}, {"day": 2, "title": "   "}, {"day": 3, "title": "Three"}, "junk",
    ]}
    entries = parse_title_entries(reply, 10)
    assert entries == {1: {"title": "One", "goal": "g", "prerequisites": "none"},
                       3: {"title": "Three", "goal": "", "prerequisites": "none"}}
    with pytest.raises(ArtifactError):
        parse_title_entries({"nope": []}, 10)


def test_apply_titles_uses_model_text_and_fallbacks(make_ctx, cur):
    ctx = make_ctx()
    skeleton = build_skeleton(INPUTS, cur)
    reply = titles_reply(10)
    del reply["days"][6]  # day 7 (review) missing
    schedule = apply_titles(skeleton, reply, cur, ctx)
    assert len(schedule["days"]) == 10
    assert schedule["days"][0]["title"] == "Title 1" and schedule["days"][0]["title_source"] == "model"
    assert schedule["days"][6]["title"] == "Review: Linear regression, Logistic regression, Gradient descent"
    assert schedule["days"][6]["title_source"] == "fallback"
    assert schedule["days"][6]["kind"] == "review" and schedule["days"][6]["module_ids"] == ["m1", "m2", "m3"]
    assert any("day 7" in w and "fallback" in w for w in ctx.warnings)


def test_schedule_days_always_has_n_days(make_ctx, cur):
    ctx = make_ctx(replies=[titles_reply(3)])  # model wrote only 3 of 10 days
    schedule = schedule_days(ctx, cur)
    assert [d["day"] for d in schedule["days"]] == list(range(1, 11))
    assert sum(1 for d in schedule["days"] if d["title_source"] == "fallback") == 7
    assert any("7 fallback titles" in r for r in ctx.reports)
    prompt = ctx.model.prompts[0]
    assert "Day 1 [study, m1] outcomes: Fit a line by least squares" in prompt
    assert "Day 10 [review, m1+m2+m3+m4]" in prompt
    assert '- m1 "Linear regression" (est. 120 min; prerequisites: none)' in prompt
    assert "Language for titles, goals and prerequisites: Italian" in prompt


def test_schedule_days_warns_when_estimates_exceed_budget(make_ctx, cur):
    ctx = make_ctx(replies=[titles_reply(10)])
    cur["modules"][3]["estimated_minutes"] = 1000  # total 1320 > 480
    schedule_days(ctx, cur)
    assert any("1320 min but the budget is 480 min" in w for w in ctx.warnings)


def test_schedule_days_retries_once_when_reply_has_no_days(make_ctx, cur):
    ctx = make_ctx(replies=[{"oops": 1}, titles_reply(10)])
    schedule = schedule_days(ctx, cur)
    assert ctx.model.calls == 2
    assert all(d["title_source"] == "model" for d in schedule["days"])


def test_validate_schedule_accepts_produced_and_rejects_wrong_count(make_ctx, cur):
    ctx = make_ctx(replies=[titles_reply(10)])
    schedule = schedule_days(ctx, cur)
    assert validate_schedule(schedule, ctx) == schedule
    with pytest.raises(ArtifactError, match="9 days instead of 10"):
        validate_schedule({**schedule, "days": schedule["days"][:9]}, ctx)
    broken = {**schedule, "days": [{**schedule["days"][0], "title": ""}] + schedule["days"][1:]}
    with pytest.raises(ArtifactError, match="day 1 is malformed"):
        validate_schedule(broken, ctx)


# The titles reply carries every day at once, so its context window must grow with N.

@pytest.mark.parametrize("n, expected", [(1, 8192), (10, 8192), (27, 8192), (28, 8208), (60, 15248)])
def test_titles_num_ctx_grows_with_the_number_of_days(n, expected):
    assert titles_num_ctx(n) == expected
    assert 8192 <= titles_num_ctx(n) <= 16384


def test_schedule_days_passes_the_scaled_num_ctx(make_ctx, cur):
    ctx = make_ctx(replies=[titles_reply(10)])
    schedule_days(ctx, cur)
    assert ctx.model.num_ctx == [titles_num_ctx(10)]
