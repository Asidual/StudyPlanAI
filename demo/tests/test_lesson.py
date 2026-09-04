"""Tests for core.lesson.build_lesson_prompt (must match the old inline code in cmd_today)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.lesson import build_lesson_prompt  # noqa: E402

PLAN = {
    "topic": "Algebra", "level": "beginner", "minutes_per_day": 45, "language": "Italian", "total_days": 2,
    "days": [
        {"day": 1, "title": "Numeri", "goal": "Contare", "prerequisites": "none"},
        {"day": 2, "title": "Somme", "goal": "Sommare"},
    ],
}


def test_prompt_contains_day_context_and_outline():
    p = build_lesson_prompt(PLAN, 2)
    assert "Today is DAY 2 of 2" in p
    assert '"Somme"' in p
    assert "Day 1: Numeri" in p and "Day 2: Somme" in p
    assert "Goal of the day: Sommare" in p
    assert "Prerequisites: none" in p  # missing key defaults to 'none'
    assert "Language of the lesson: Italian" in p


def test_explanation_minutes_is_40_percent_with_floor_of_5():
    assert "about 18 minutes of reading" in build_lesson_prompt(PLAN, 1)
    assert "about 5 minutes of reading" in build_lesson_prompt({**PLAN, "minutes_per_day": 10}, 1)


def test_language_defaults_to_english():
    plan = {k: v for k, v in PLAN.items() if k != "language"}
    assert "Language of the lesson: English" in build_lesson_prompt(plan, 1)
