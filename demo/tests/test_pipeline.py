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
