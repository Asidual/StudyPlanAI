"""Tests for the Reviewer role and the single repair round."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import CLEAN_REVIEW, CURRICULUM_REPLY, INPUTS, titles_reply  # noqa: E402
from core.context import ArtifactError  # noqa: E402
from core.parsing import ModelOutputError  # noqa: E402
from core.roles import reviewer as V  # noqa: E402
from core.roles.curriculum import validate_curriculum  # noqa: E402
from core.roles.scheduler import apply_titles, build_skeleton  # noqa: E402

ISSUE_DAY3 = {"day": 3, "type": "forward_reference", "description": "Needs day 5's loss.", "fix_hint": "Use MSE only."}
REVIEW_WITH_ISSUES = {"summary": "One problem.", "issues": [ISSUE_DAY3, {"day": 5, "type": "duplicate", "description": "Repeats 3."}]}


@pytest.fixture
def cur(make_ctx):
    return validate_curriculum(copy.deepcopy(CURRICULUM_REPLY), make_ctx())


@pytest.fixture
def schedule(make_ctx, cur):
    return apply_titles(build_skeleton(INPUTS, cur), titles_reply(10), cur, make_ctx())


# --- validate_review ---------------------------------------------------------

def test_validate_review_normalises_and_derives_flagged_days(make_ctx):
    ctx = make_ctx()
    reply = {"verdict": "reject", "summary": " s ", "issues": [
        {"day": 5, "type": "duplicate", "description": "b"},
        {"day": 3, "type": "weird", "description": "a", "fix_hint": None},
        {"day": 3, "type": "other", "description": "a2"},
        {"day": 99, "type": "other", "description": "out of range"},
        {"day": "3", "type": "other", "description": "string day"},
        {"day": 2, "type": "other", "description": "   "},
        "junk",
    ]}
    review = V.validate_review(reply, ctx)
    assert review["skipped"] is False and review["summary"] == "s"
    assert review["flagged_days"] == [3, 5]
    assert [i["type"] for i in review["issues"]] == ["duplicate", "other", "other", "other", "other"]
    assert review["issues"][3]["day"] is None and review["issues"][4]["day"] is None
    assert review["issues"][1]["fix_hint"] == ""
    assert "verdict" not in review
    assert len([w for w in ctx.warnings if "outside 1..10" in w]) == 2
    assert any("without description" in w for w in ctx.warnings)


def test_validate_review_hard_failure_and_skipped(make_ctx):
    ctx = make_ctx()
    with pytest.raises(ArtifactError):
        V.validate_review({"issues": "none"}, ctx)
    assert V.validate_review({}, ctx) == {"skipped": False, "summary": "", "issues": [], "flagged_days": []}
    assert V.validate_review({"skipped": True}, ctx) == V.skipped_review()


# --- review_schedule ---------------------------------------------------------

def test_review_schedule_success(make_ctx, cur, schedule):
    ctx = make_ctx(replies=[REVIEW_WITH_ISSUES])
    review = V.review_schedule(ctx, cur, schedule)
    assert review["flagged_days"] == [3, 5]
    prompt = ctx.model.prompts[0]
    assert 'Day 3 [study, m2] "Title 3" | goal: Goal 3 | prerequisites: Day 2' in prompt
    assert '- m2 "Logistic regression"' in prompt
    assert any("2 issue(s), 2 day(s) to repair" in r for r in ctx.reports)


def test_review_schedule_degrades_after_two_bad_replies(make_ctx, cur, schedule):
    ctx = make_ctx(replies=[{"issues": "x"}, {"issues": "y"}])
    assert V.review_schedule(ctx, cur, schedule) == V.skipped_review()
    assert ctx.model.calls == 2
    assert any("accepted without review" in w for w in ctx.warnings)
    ctx2 = make_ctx(replies=[ModelOutputError("truncated")])
    assert V.review_schedule(ctx2, cur, schedule) == V.skipped_review()


# --- repair ------------------------------------------------------------------

def test_apply_and_merge_repair(make_ctx, schedule):
    ctx = make_ctx()
    reply = {"days": [{"day": 3, "title": "Fixed 3", "goal": "g3", "prerequisites": "Day 2"},
                      {"day": 4, "title": "Not flagged"}]}
    regenerated = V.apply_repair(schedule, reply, [3, 5], ctx)
    assert [d["day"] for d in regenerated] == [3]
    assert regenerated[0]["title"] == "Fixed 3" and regenerated[0]["kind"] == "study" and regenerated[0]["module_ids"] == ["m2"]
    assert any("day 5" in w and "keeping the original" in w for w in ctx.warnings)
    merged = V.merge_repair(schedule["days"], regenerated)
    assert merged[2]["title"] == "Fixed 3" and merged[3]["title"] == "Title 4" and len(merged) == 10


def test_repair_schedule_regenerates_then_re_reviews(make_ctx, cur, schedule):
    review = V.validate_review(REVIEW_WITH_ISSUES, make_ctx())
    repair_reply = {"days": [{"day": 3, "title": "Fixed 3", "goal": "g", "prerequisites": "Day 2"},
                             {"day": 5, "title": "Fixed 5", "goal": "g", "prerequisites": "Day 4"}]}
    ctx = make_ctx(replies=[repair_reply, CLEAN_REVIEW])
    repair = V.repair_schedule(ctx, cur, schedule, review)
    assert ctx.model.calls == 2
    assert repair["flagged_days"] == [3, 5]
    assert [d["title"] for d in repair["regenerated"]] == ["Fixed 3", "Fixed 5"]
    assert repair["review_after"]["flagged_days"] == []
    repair_prompt, review_prompt = ctx.model.prompts
    assert "Rewrite days 3, 5." in repair_prompt
    assert "- day 3 (forward_reference): Needs day 5's loss. Fix: Use MSE only." in repair_prompt
    assert '"Fixed 3"' in review_prompt and '"Title 4"' in review_prompt  # re-review sees the repaired plan


def test_repair_schedule_keeps_originals_when_rewrite_fails(make_ctx, cur, schedule):
    review = V.validate_review(REVIEW_WITH_ISSUES, make_ctx())
    ctx = make_ctx(replies=[{"nope": 1}, {"nope": 2}, REVIEW_WITH_ISSUES])
    repair = V.repair_schedule(ctx, cur, schedule, review)
    assert ctx.model.calls == 3  # two failed rewrites, then the re-review still runs
    assert repair["regenerated"] == []
    assert repair["review_after"]["flagged_days"] == [3, 5]
    assert any("keeping the original days" in w for w in ctx.warnings)


def test_validate_repair(make_ctx):
    ctx = make_ctx()
    good = {"flagged_days": [3], "regenerated": [{"day": 3, "kind": "study", "module_ids": ["m2"], "outcomes": [],
                                                   "title": "T", "goal": "", "prerequisites": "none", "title_source": "model"}],
            "review_after": {"summary": "", "issues": []}}
    out = V.validate_repair(good, ctx)
    assert out["flagged_days"] == [3] and out["regenerated"] == good["regenerated"]
    assert out["review_after"]["flagged_days"] == []
    with pytest.raises(ArtifactError):
        V.validate_repair({"flagged_days": [3]}, ctx)
    with pytest.raises(ArtifactError):
        V.validate_repair({**good, "regenerated": [{"day": 3, "title": ""}]}, ctx)
