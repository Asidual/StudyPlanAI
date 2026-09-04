"""Tests for core.pipeline: stage() resume/invalidation, then build_plan end-to-end with fakes."""

import sys
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.context import ArtifactError, PipelineError  # noqa: E402
from core.parsing import ModelOutputError  # noqa: E402
from core.pipeline import stage  # noqa: E402


def accept(obj, ctx):
    return obj


def reject_broken(obj, ctx):
    if "broken" in obj:
        raise ArtifactError("broken flag present")
    return obj


def raiser(exc):
    def _produce():
        raise exc
    return _produce


# --- stage() -----------------------------------------------------------------

def test_stage_runs_producer_and_saves(make_ctx):
    ctx = make_ctx()
    out = stage(ctx, "03_curriculum", accept, lambda: {"modules": [1]})
    assert out == {"modules": [1]}
    assert ctx.store.load("03_curriculum") == {"modules": [1]}


def test_stage_reuses_valid_artifact_without_calling_producer(make_ctx):
    ctx = make_ctx()
    ctx.store.save("03_curriculum", {"modules": [1]})
    called = []
    out = stage(ctx, "03_curriculum", accept, lambda: called.append(1) or {"modules": [2]})
    assert out == {"modules": [1]}
    assert called == []
    assert any("resume" in r and "03_curriculum" in r for r in ctx.reports)


def test_stage_regenerates_invalid_artifact_and_deletes_later_ones(make_ctx):
    ctx = make_ctx()
    ctx.store.save("03_curriculum", {"broken": True})
    ctx.store.save("04_schedule", {"stale": True})
    ctx.store.save("05_review", {"stale": True})
    out = stage(ctx, "03_curriculum", reject_broken, lambda: {"modules": [3]})
    assert out == {"modules": [3]}
    assert ctx.store.load("03_curriculum") == {"modules": [3]}
    assert ctx.store.load("04_schedule") is None
    assert ctx.store.load("05_review") is None
    assert any("03_curriculum.json is invalid" in w for w in ctx.warnings)


def test_stage_wraps_role_failures_in_pipeline_error_and_saves_nothing(make_ctx):
    ctx = make_ctx()
    for exc in (ArtifactError("shape"), ModelOutputError("truncated")):
        with pytest.raises(PipelineError) as info:
            stage(ctx, "04_schedule", accept, raiser(exc))
        assert "04_schedule" in str(info.value)
        assert "resume" in str(info.value)
    assert ctx.store.load("04_schedule") is None


def test_stage_lets_connection_errors_through(make_ctx):
    ctx = make_ctx()
    with pytest.raises(requests.ConnectionError):
        stage(ctx, "04_schedule", accept, raiser(requests.ConnectionError("down")))


# --- build_plan --------------------------------------------------------------

import copy  # noqa: E402

from conftest import CLEAN_REVIEW, CURRICULUM_REPLY, FakeSearch, INPUTS, titles_reply  # noqa: E402
from core.pipeline import PIPELINE_VERSION, build_plan  # noqa: E402
from core.roles.scheduler import titles_num_ctx  # noqa: E402
from storage.json_store import ARTIFACT_NAMES  # noqa: E402

HITS = [{"title": "ML", "url": "https://a.org/ml", "snippet": "excerpt"}]
QUERIES_REPLY = {"queries": ["ml overview", "ml syllabus", "ml terms"]}
DISTIL_REPLY = {"subtopics": [{"name": "Regression", "why": "core"}],
                "resources": [{"title": "ML", "url": "https://a.org/ml", "why": "good"}]}
ISSUE_DAY3 = {"day": 3, "type": "forward_reference", "description": "Uses day 5.", "fix_hint": "Drop it."}


def local_replies(n_days=10):
    return [copy.deepcopy(CURRICULUM_REPLY), titles_reply(n_days), CLEAN_REVIEW]


def test_build_plan_fully_local(make_ctx):
    ctx = make_ctx(replies=local_replies())
    plan = build_plan(ctx)
    assert ctx.model.calls == 3
    # curriculum gets the larger context, the titles call one scaled to the plan length
    assert ctx.model.num_ctx == [16384, titles_num_ctx(10), None]
    assert plan["total_days"] == 10 and [d["day"] for d in plan["days"]] == list(range(1, 11))
    assert plan["topic"] == INPUTS.topic and plan["level"] == "beginner" and plan["language"] == "Italian"
    assert plan["model"] == "fake-model" and plan["current_day"] == 1
    assert plan["summary"] == "From linear models to decision trees."
    assert plan["days"][0] == {"day": 1, "title": "Title 1", "goal": "Goal 1", "prerequisites": "none",
                               "kind": "study", "module_ids": ["m1"]}
    assert plan["days"][9]["kind"] == "review"
    assert [m["id"] for m in plan["modules"]] == ["m1", "m2", "m3", "m4"]
    assert plan["resources"] == []
    build = plan["build"]
    assert build["pipeline_version"] == PIPELINE_VERSION == 1
    assert build["web_research"] is False and build["search_provider"] == "none"
    assert build["repaired_days"] == [] and build["remaining_issues"] == [] and build["warnings"] == []
    assert isinstance(build["duration_seconds"], int)
    for name in ARTIFACT_NAMES[:6]:
        assert ctx.store.load(name) is not None, name
    assert ctx.store.load("06_repair") is None
    assert ctx.store.load("01_queries")["skipped"] is True
    assert ctx.store.load("02_sources")["reason"] == "no_api_key"
    inputs = ctx.store.load("00_inputs")
    assert inputs["status"] == "complete" and inputs["topic"] == INPUTS.topic and inputs["model"] == "fake-model"
    assert "[5/5] Repair: not needed" in ctx.reports


def test_build_plan_with_web_research(make_ctx):
    search = FakeSearch(HITS)
    ctx = make_ctx(replies=[QUERIES_REPLY, DISTIL_REPLY] + local_replies(), search=search)
    plan = build_plan(ctx)
    assert ctx.model.calls == 5
    assert search.queries == QUERIES_REPLY["queries"]
    assert plan["build"]["web_research"] is True and plan["build"]["search_provider"] == "fake"
    assert plan["resources"] == [{"title": "ML", "url": "https://a.org/ml", "why": "good"}]
    assert "- Regression: core" in ctx.model.prompts[2]  # sources reached the curriculum prompt


def test_build_plan_repairs_once_and_reports_leftovers(make_ctx):
    review1 = {"summary": "s", "issues": [ISSUE_DAY3]}
    fix = {"days": [{"day": 3, "title": "Fixed 3", "goal": "g", "prerequisites": "Day 2"}]}
    still_bad = {"summary": "s", "issues": [{"day": 3, "type": "other", "description": "Still meh."}]}
    ctx = make_ctx(replies=[copy.deepcopy(CURRICULUM_REPLY), titles_reply(10), review1, fix, still_bad])
    plan = build_plan(ctx)
    assert ctx.model.calls == 5  # curriculum, titles, review, repair, re-review - and nothing more
    assert plan["days"][2]["title"] == "Fixed 3" and plan["days"][3]["title"] == "Title 4"
    assert plan["build"]["repaired_days"] == [3]
    assert plan["build"]["remaining_issues"] == [{"day": 3, "type": "other", "description": "Still meh.", "fix_hint": ""}]
    repair = ctx.store.load("06_repair")
    assert repair["flagged_days"] == [3] and repair["review_after"]["flagged_days"] == [3]


def test_build_plan_has_n_days_even_when_titles_are_short(make_ctx):
    ctx = make_ctx(replies=[copy.deepcopy(CURRICULUM_REPLY), titles_reply(2), CLEAN_REVIEW])
    plan = build_plan(ctx)
    assert len(plan["days"]) == 10
    assert plan["days"][5]["title"] == "Gradient descent: Learning rate effects"
    assert len([w for w in plan["build"]["warnings"] if "fallback" in w]) == 8


def test_build_plan_fatal_keeps_artifacts_and_resumes(make_ctx, tmp_path):
    ctx = make_ctx(replies=[ModelOutputError("truncated"), ModelOutputError("truncated")])
    with pytest.raises(PipelineError, match="03_curriculum"):
        build_plan(ctx)
    assert ctx.store.status() == "in_progress"
    assert ctx.store.load("02_sources") is not None and ctx.store.load("03_curriculum") is None

    ctx2 = make_ctx(replies=local_replies())  # same tmp_path -> same store
    plan = build_plan(ctx2)
    assert ctx2.model.calls == 3
    assert "[resume] 01_queries.json reused" in ctx2.reports and "[resume] 02_sources.json reused" in ctx2.reports
    assert plan["total_days"] == 10 and ctx2.store.status() == "complete"


def test_build_plan_resumes_after_curriculum_and_skips_its_model_call(make_ctx):
    first = make_ctx(replies=[copy.deepcopy(CURRICULUM_REPLY), ModelOutputError("x"), ModelOutputError("x")])
    with pytest.raises(PipelineError, match="04_schedule"):
        build_plan(first)
    second = make_ctx(replies=[titles_reply(10), CLEAN_REVIEW])
    plan = build_plan(second)
    assert second.model.calls == 2 and second.model.num_ctx == [titles_num_ctx(10), None]
    assert plan["modules"][0]["title"] == "Linear regression"


def test_build_plan_regenerates_invalid_saved_artifact(make_ctx):
    ctx = make_ctx(replies=local_replies())
    ctx.store.save("00_inputs", {**INPUTS.as_dict(), "status": "in_progress"})
    ctx.store.save("01_queries", {"skipped": True, "reason": "no_api_key", "queries": [], "results": []})
    ctx.store.save("02_sources", {"skipped": True, "reason": "no_api_key"})
    ctx.store.save("03_curriculum", {"modules": "garbage"})
    ctx.store.save("04_schedule", {"stale": True})
    plan = build_plan(ctx)
    assert ctx.model.calls == 3
    assert any("03_curriculum.json is invalid" in w for w in ctx.warnings)
    assert plan["days"][0]["title"] == "Title 1"
