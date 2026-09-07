"""Tests for core.lesson.build_lesson_prompt (must match the old inline code in cmd_today)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.lesson import build_lesson_prompt  # noqa: E402

import pytest
from conftest import FakeModel
from core.context import ArtifactError
from core.lesson import generate_lesson, validate_exercise_list, validate_lesson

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


GOOD = {
    "day": 1, "title": "Numeri", "explanation": "Un testo.", "key_points": ["k1", " "],
    "exercises": [{"question": "q", "solution": "s"}],
    "quiz": [{"question": "Q", "options": ["a", "b", "c", "d"], "answer": 2}],
}


def warns():
    out = []
    return out, out.append


def test_validate_lesson_keeps_a_good_reply_and_drops_blank_key_points():
    seen, warn = warns()
    lesson = validate_lesson(dict(GOOD), 1, "Numeri", warn)
    assert lesson["key_points"] == ["k1"]
    assert lesson["exercises"] == [{"question": "q", "solution": "s"}]
    assert lesson["quiz"] == GOOD["quiz"]
    assert seen == []


def test_validate_lesson_refuses_a_reply_with_no_explanation():
    with pytest.raises(ArtifactError):
        validate_lesson({**GOOD, "explanation": "   "}, 1, "Numeri", warns()[1])


def test_validate_lesson_refuses_a_reply_with_neither_exercises_nor_quiz():
    with pytest.raises(ArtifactError):
        validate_lesson({**GOOD, "exercises": [], "quiz": []}, 1, "Numeri", warns()[1])


def test_validate_lesson_drops_a_question_whose_options_are_not_distinct():
    """Observed on 2026-09-07: two options differing only by a trailing space, identical on screen."""
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["abc", "abc ", "x", "y"], "answer": 0}]}
    lesson = validate_lesson(reply, 1, "Numeri", warn)
    assert lesson["quiz"] == [] and lesson["exercises"]  # survives on its exercises
    assert any("identical options" in w for w in seen)


def test_validate_lesson_drops_a_question_whose_answer_is_out_of_range():
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["a", "b"], "answer": 5}]}
    assert validate_lesson(reply, 1, "Numeri", warn)["quiz"] == []
    assert any("outside its options" in w for w in seen)


def test_validate_lesson_drops_a_question_with_an_empty_option():
    """Removing the blank one instead would shift the indices under the answer."""
    seen, warn = warns()
    reply = {**GOOD, "quiz": [{"question": "Q", "options": ["a", "", "c"], "answer": 2}]}
    assert validate_lesson(reply, 1, "Numeri", warn)["quiz"] == []


def test_validate_lesson_takes_the_day_and_the_title_from_the_plan():
    seen, warn = warns()
    lesson = validate_lesson({**GOOD, "day": 7, "title": ""}, 1, "Numeri", warn)
    assert lesson["day"] == 1 and lesson["title"] == "Numeri"
    assert len(seen) == 2


def test_validate_exercise_list_drops_a_half_written_exercise():
    seen, warn = warns()
    kept = validate_exercise_list(
        [{"question": "q", "solution": "s"}, {"question": "q2"}, "nonsense"], warn)
    assert kept == [{"question": "q", "solution": "s"}]
    assert len(seen) == 2


def test_generate_lesson_retries_once_on_a_bad_reply():
    plan = {**PLAN, "days": [{"day": 1, "title": "Numeri", "goal": "g", "prerequisites": "none"},
                             {"day": 2, "title": "Somme", "goal": "g"}]}
    model = FakeModel([{"explanation": ""}, dict(GOOD)])
    lesson = generate_lesson(model, plan, 1, lambda m: None)
    assert model.calls == 2 and lesson["title"] == "Numeri"
    assert "Today is DAY 1 of 2" in model.prompts[0]
