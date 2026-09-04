"""Tests for core.context: BuildContext.warn and the call_role retry helper."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.context import ArtifactError, PlanInputs, call_role  # noqa: E402
from core.parsing import ModelOutputError  # noqa: E402


def strict(obj, ctx):
    if "ok" not in obj:
        raise ArtifactError("missing ok")
    return {"validated": True}


def test_plan_inputs_as_dict():
    assert PlanInputs("T", 3, 30, "beginner", "English").as_dict() == {
        "topic": "T", "total_days": 3, "minutes_per_day": 30, "level": "beginner", "language": "English"}


def test_warn_records_and_reports(make_ctx):
    ctx = make_ctx()
    ctx.warn("something")
    assert ctx.warnings == ["something"]
    assert ctx.reports == ["[warn] something"]


def test_call_role_returns_validated_reply(make_ctx):
    ctx = make_ctx(replies=[{"ok": 1}])
    assert call_role(ctx, "x", "prompt", strict, num_ctx=999) == {"validated": True}
    assert ctx.model.prompts == ["prompt"]
    assert ctx.model.num_ctx == [999]


def test_call_role_retries_once_on_artifact_error(make_ctx):
    ctx = make_ctx(replies=[{"bad": 1}, {"ok": 1}])
    assert call_role(ctx, "curriculum", "prompt", strict) == {"validated": True}
    assert ctx.model.calls == 2
    assert ctx.model.prompts == ["prompt", "prompt"]
    assert any("curriculum: reply failed validation" in w for w in ctx.warnings)


def test_call_role_gives_up_after_second_artifact_error(make_ctx):
    ctx = make_ctx(replies=[{"bad": 1}, {"bad": 2}])
    with pytest.raises(ArtifactError, match="missing ok"):
        call_role(ctx, "x", "prompt", strict)
    assert ctx.model.calls == 2


def test_call_role_lets_model_output_error_through_unchanged(make_ctx):
    ctx = make_ctx(replies=[ModelOutputError("truncated")])
    with pytest.raises(ModelOutputError):
        call_role(ctx, "x", "prompt", strict)
    assert ctx.model.calls == 1
