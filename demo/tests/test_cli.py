"""Tests for delivery.cli: commands run against a tmp JsonStorage with input() and the model patched."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery.cli as cli  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "ollama_url": "http://localhost:11434", "language": "Italian"}
PLAN = {
    "topic": "Algebra", "total_days": 2, "minutes_per_day": 30, "level": "beginner", "language": "Italian",
    "model": "test-model", "created": "2026-09-04", "current_day": 1, "summary": "",
    "days": [{"day": 1, "title": "Numeri", "goal": "g", "prerequisites": "none"},
             {"day": 2, "title": "Somme", "goal": "g", "prerequisites": "Day 1"}],
}
LESSON = {"day": 1, "title": "Numeri", "explanation": "Testo", "key_points": [], "exercises": [], "quiz": []}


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
    with patch.object(cli, "call_model", return_value=LESSON) as cm, patch("builtins.input", return_value="y"):
        cli.cmd_today(CFG, storage)
    cm.assert_called_once()
    assert "Today is DAY 1 of 2" in cm.call_args.args[1]
    assert storage.load_lesson(1) == LESSON
    assert storage.load_plan()["current_day"] == 2
    assert "Tomorrow: Day 2 - Somme" in capsys.readouterr().out


def test_today_reuses_saved_lesson_without_model(storage, capsys):
    storage.save_plan(PLAN)
    storage.save_lesson(1, LESSON)
    with patch.object(cli, "call_model") as cm, patch("builtins.input", return_value="n"):
        cli.cmd_today(CFG, storage)
    cm.assert_not_called()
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
