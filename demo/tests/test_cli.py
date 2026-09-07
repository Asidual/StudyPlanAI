"""Tests for delivery.cli: commands run against a tmp JsonStorage with input() and the model patched."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import FakeModel  # noqa: E402
import delivery.cli as cli  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "ollama_url": "http://localhost:11434", "language": "Italian"}
PLAN = {
    "topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner", "language": "Italian",
    "model": "test-model", "created": "2026-09-04", "current_day": 1, "summary": "",
    "days": [{"day": 1, "title": "Numeri", "goal": "g", "prerequisites": "none"},
             {"day": 2, "title": "Somme", "goal": "g", "prerequisites": "Day 1"}],
}
LESSON = {"day": 1, "title": "Numeri", "explanation": "Testo", "key_points": [],
          "exercises": [], "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 1}]}


@pytest.fixture
def storage(tmp_path):
    return JsonStorage(tmp_path)


def test_status_without_plan_exits(storage):
    with pytest.raises(SystemExit, match="No plan found"):
        cli.cmd_status(CFG, storage)


def test_status_prints_progress(storage, capsys):
    storage.save_plan({**PLAN, "current_day": 2})
    cli.cmd_status(CFG, storage)
    out = capsys.readouterr().out
    assert "Progress: 1/2 days completed" in out
    assert "[x] Day  1: Numeri" in out
    assert "[>] Day  2: Somme" in out


def test_today_generates_saves_and_advances(storage, capsys):
    storage.save_plan(PLAN)
    model = FakeModel([LESSON])
    with patch.object(cli, "LocalModelClient", lambda cfg: model), \
         patch("builtins.input", return_value="y"):
        cli.cmd_today(CFG, storage)
    assert model.calls == 1
    assert "Today is DAY 1 of 2" in model.prompts[0]
    assert storage.load_lesson(1) == LESSON
    assert storage.load_plan()["current_day"] == 2
    assert "Tomorrow: Day 2 - Somme" in capsys.readouterr().out


def test_today_reuses_saved_lesson_without_model(storage, capsys):
    storage.save_plan(PLAN)
    storage.save_lesson(1, LESSON)
    model = FakeModel([])
    with patch.object(cli, "LocalModelClient", lambda cfg: model), \
         patch("builtins.input", return_value="n"):
        cli.cmd_today(CFG, storage)
    assert model.calls == 0
    assert "already generated" in capsys.readouterr().out
    assert storage.load_plan()["current_day"] == 1


def test_today_after_last_day_says_completed(storage, capsys):
    storage.save_plan({**PLAN, "current_day": 3})
    cli.cmd_today(CFG, storage)
    assert "Plan completed" in capsys.readouterr().out


def test_reset_deletes_plan_and_lessons(storage):
    storage.save_plan(PLAN)
    storage.save_lesson(1, LESSON)
    with patch("builtins.input", return_value="y"):
        cli.cmd_reset(CFG, storage)
    assert not storage.plan_exists()
    assert storage.load_lesson(1) is None


def test_main_rejects_unknown_backend(tmp_path):
    with patch.object(cli, "load_config", return_value={"backend": "nope", "model": "m"}):
        with pytest.raises(SystemExit, match="Unknown backend"):
            cli.main(["status"])


# --- create (pipeline wiring) --------------------------------------------------

from core.context import PlanInputs  # noqa: E402

ANSWERS = ["Algebra lineare", "3", "30", "beginner"]
BUILT = {**PLAN, "topic": "Algebra lineare", "total_days": 3, "minutes_per_day": 30,
         "days": [{"day": d, "title": f"T{d}", "goal": "g", "prerequisites": "none", "kind": "study", "module_ids": ["m1"]} for d in (1, 2, 3)],
         "build": {"warnings": ["w1"], "remaining_issues": [{"day": 2, "type": "other", "description": "meh", "fix_hint": ""}]}}


def test_create_asks_four_questions_and_runs_pipeline(storage, capsys):
    storage.save_lesson(1, LESSON)  # stale lessons from a previous plan
    with patch("builtins.input", side_effect=ANSWERS) as inp, patch.object(cli, "build_plan", return_value=BUILT) as bp:
        cli.cmd_create(CFG, storage, environ={})
    assert inp.call_count == 4
    ctx = bp.call_args.args[0]
    assert ctx.inputs == PlanInputs("Algebra lineare", 3, 30, "beginner", "Italian")
    assert ctx.search is None and ctx.search_provider == "none" and ctx.model_name == "test-model"
    assert ctx.num_ctx_curriculum == 16384 and ctx.max_results_per_query == 5
    assert ctx.store.build_dir == storage.build_dir
    assert storage.load_plan() == BUILT
    assert storage.load_lesson(1) is None
    out = capsys.readouterr().out
    assert "web research off" in out and "about 10 minutes" in out
    assert "[ ] Day  2: T2" in out  # print_plan
    assert "Warnings:" in out and "- w1" in out
    assert "Unresolved review issues:" in out and "day 2" in out and "meh" in out


def test_create_passes_config_and_env_to_the_pipeline(storage):
    cfg = {**CFG, "num_ctx_curriculum": 12000, "search": {"provider": "tavily", "max_results_per_query": 2}}
    with patch("builtins.input", side_effect=ANSWERS), patch.object(cli, "build_plan", return_value=BUILT) as bp:
        cli.cmd_create(cfg, storage, environ={"STUDYPLAN_SEARCH_API_KEY": "k"})
    ctx = bp.call_args.args[0]
    assert ctx.search is not None and ctx.search.name == "tavily" and ctx.search_provider == "tavily"
    assert ctx.num_ctx_curriculum == 12000 and ctx.max_results_per_query == 2
    assert "k" not in str(ctx.store.load("00_inputs"))  # the key never lands in an artifact


def test_create_resume_uses_saved_inputs_and_asks_nothing_else(storage, capsys):
    store = storage.build_store()
    store.save("00_inputs", {"topic": "Reti", "total_days": 7, "minutes_per_day": 45, "level": "advanced",
                             "language": "Italian", "status": "in_progress"})
    store.save("01_queries", {"skipped": True, "reason": "no_api_key", "queries": [], "results": []})
    with patch("builtins.input", side_effect=["y"]) as inp, patch.object(cli, "build_plan", return_value=BUILT) as bp:
        cli.cmd_create(CFG, storage, environ={})
    assert inp.call_count == 1
    assert bp.call_args.args[0].inputs == PlanInputs("Reti", 7, 45, "advanced", "Italian")
    assert store.load("01_queries") is not None  # nothing wiped
    assert "interrupted plan build" in capsys.readouterr().out.lower()


def test_create_resume_declined_wipes_build_and_asks_questions(storage):
    store = storage.build_store()
    store.save("00_inputs", {"topic": "Reti", "total_days": 7, "minutes_per_day": 45, "level": "advanced",
                             "language": "Italian", "status": "in_progress"})
    with patch("builtins.input", side_effect=["n"] + ANSWERS) as inp, patch.object(cli, "build_plan", return_value=BUILT) as bp:
        cli.cmd_create(CFG, storage, environ={})
    assert inp.call_count == 5
    assert bp.call_args.args[0].inputs.topic == "Algebra lineare"


def test_create_does_not_offer_resume_for_a_complete_build(storage):
    store = storage.build_store()
    store.save("00_inputs", {"topic": "Old", "total_days": 2, "minutes_per_day": 10, "level": "beginner",
                             "language": "Italian", "status": "complete"})
    with patch("builtins.input", side_effect=ANSWERS) as inp, patch.object(cli, "build_plan", return_value=BUILT):
        cli.cmd_create(CFG, storage, environ={})
    assert inp.call_count == 4
    assert store.load("00_inputs") is None  # wiped before the fresh build


def test_create_overwrite_declined_touches_nothing(storage):
    storage.save_plan(PLAN)
    with patch("builtins.input", side_effect=["n"]), patch.object(cli, "build_plan") as bp:
        cli.cmd_create(CFG, storage, environ={})
    bp.assert_not_called()
    assert storage.load_plan() == PLAN


def test_reset_also_wipes_build_artifacts(storage):
    storage.save_plan(PLAN)
    storage.build_store().save("00_inputs", {"status": "complete"})
    with patch("builtins.input", return_value="y"):
        cli.cmd_reset(CFG, storage)
    assert storage.build_store().status() is None
    assert not storage.build_dir.exists()


def test_web_command_is_registered():
    assert cli.COMMANDS["web"] is cli.cmd_web


def test_web_serves_the_app_on_localhost(storage):
    with patch("uvicorn.run") as run, patch("webbrowser.open") as browser:
        cli.cmd_web(CFG, storage, port=8123)
    run.assert_called_once()
    assert run.call_args.kwargs["host"] == "127.0.0.1"
    assert run.call_args.kwargs["port"] == 8123
    browser.assert_called_once_with("http://127.0.0.1:8123")


def test_web_can_skip_the_browser(storage):
    with patch("uvicorn.run"), patch("webbrowser.open") as browser:
        cli.cmd_web(CFG, storage, open_browser=False)
    browser.assert_not_called()
