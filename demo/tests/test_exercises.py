"""Tests for core.exercises: the cap, the duplicate check, the prompt. No model, no network."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from conftest import FakeModel  # noqa: E402
from core.context import ArtifactError  # noqa: E402
from core.exercises import (  # noqa: E402
    BATCH, MAX_EXERCISES_PER_DAY, all_questions, build_more_exercises_prompt,
    generate_more_exercises, remaining_slots, validate_exercises,
)

PLAN = {
    "topic": "Algebra Lineare", "level": "beginner", "language": "Italian",
    "total_days": 2, "minutes_per_day": 60,
    "days": [{"day": 1, "title": "Vettori", "goal": "Capire i vettori", "prerequisites": "none"},
             {"day": 2, "title": "Matrici", "goal": "g"}],
}
LESSON = {
    "day": 1, "title": "Vettori", "explanation": "t",
    "exercises": [{"question": "Calcola la norma di $(3,4)$", "solution": "5"}],
    "extra_exercises": [{"question": "Somma $(1,1)$ e $(2,2)$", "solution": "$(3,3)$"}],
}


def warns():
    out = []
    return out, out.append


def test_all_questions_covers_originals_and_extras():
    assert all_questions(LESSON) == ["Calcola la norma di $(3,4)$", "Somma $(1,1)$ e $(2,2)$"]


def test_all_questions_survives_a_lesson_without_the_key():
    assert all_questions({"day": 1}) == []


def test_remaining_slots_counts_down_to_the_cap():
    assert remaining_slots(LESSON) == MAX_EXERCISES_PER_DAY - 2
    full = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(MAX_EXERCISES_PER_DAY)]}
    assert remaining_slots(full) == 0


def test_prompt_carries_the_day_and_the_questions_to_avoid():
    p = build_more_exercises_prompt(PLAN, 1, LESSON)
    assert "Vettori" in p and "Capire i vettori" in p
    assert "Calcola la norma di $(3,4)$" in p and "Somma $(1,1)$ e $(2,2)$" in p
    assert str(BATCH) in p


def test_validate_exercises_drops_a_repeat_of_an_existing_question():
    seen, warn = warns()
    reply = {"exercises": [
        {"question": "calcola  la NORMA di $(3,4)$", "solution": "5"},
        {"question": "Nuovo esercizio", "solution": "sol"},
    ]}
    kept = validate_exercises(reply, all_questions(LESSON), 3, warn)
    assert kept == [{"question": "Nuovo esercizio", "solution": "sol"}]
    assert any("repeat" in w for w in seen)


def test_validate_exercises_drops_a_repeat_inside_the_same_reply():
    seen, warn = warns()
    reply = {"exercises": [{"question": "Nuovo", "solution": "a"}, {"question": "nuovo", "solution": "b"}]}
    assert validate_exercises(reply, [], 3, warn) == [{"question": "Nuovo", "solution": "a"}]


def test_validate_exercises_stops_at_the_limit():
    reply = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(5)]}
    assert len(validate_exercises(reply, [], 2, warns()[1])) == 2


def test_validate_exercises_raises_when_nothing_is_new():
    reply = {"exercises": [{"question": "Calcola la norma di $(3,4)$", "solution": "5"}]}
    with pytest.raises(ArtifactError):
        validate_exercises(reply, all_questions(LESSON), 3, warns()[1])


def test_validate_exercises_raises_on_a_reply_that_is_not_an_object():
    with pytest.raises(ArtifactError):
        validate_exercises(["nope"], [], 3, warns()[1])


def test_generate_more_exercises_asks_for_what_fits_and_retries_once():
    lesson = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(10)]}
    model = FakeModel([
        {"exercises": []},  # nothing usable -> one retry
        {"exercises": [{"question": "a", "solution": "sa"},
                       {"question": "b", "solution": "sb"},
                       {"question": "c", "solution": "sc"}]},
    ])
    kept = generate_more_exercises(model, PLAN, 1, lesson, lambda m: None)
    assert model.calls == 2
    assert [e["question"] for e in kept] == ["a", "b"]  # 12 - 10 slots left, not BATCH


def test_generate_more_exercises_refuses_a_full_day():
    full = {"exercises": [{"question": f"q{i}", "solution": "s"} for i in range(MAX_EXERCISES_PER_DAY)]}
    with pytest.raises(ArtifactError):
        generate_more_exercises(FakeModel([]), PLAN, 1, full, lambda m: None)
