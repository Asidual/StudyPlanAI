"""Tests for delivery.web.service: validation, grading, progress. No model, no network."""

import sys
from datetime import date
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import delivery.web.service as service  # noqa: E402
from storage.json_store import JsonStorage  # noqa: E402

CFG = {"backend": "ollama", "model": "test-model", "language": "Italian"}
PLAN = {
    "topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "beginner",
    "language": "Italian", "model": "test-model", "created": "2026-09-01", "current_day": 1,
    "summary": "", "days": [{"day": d, "title": f"T{d}", "goal": "g", "prerequisites": "none",
                             "kind": "study", "module_ids": ["a"]} for d in (1, 2, 3)],
}
LESSON = {
    "day": 1, "title": "T1", "explanation": "Testo", "key_points": ["k"],
    "exercises": [{"question": "q", "solution": "s"}],
    "quiz": [{"question": "Q1", "options": ["a", "b", "c", "d"], "answer": 1},
             {"question": "Q2", "options": ["a", "b", "c", "d"], "answer": 3}],
}


@pytest.fixture
def storage(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_plan(dict(PLAN))
    s.save_lesson(1, dict(LESSON))
    return s


def test_validate_inputs_accepts_a_good_body_and_takes_language_from_config():
    inputs = service.validate_inputs(
        {"topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "beginner"}, CFG)
    assert inputs.topic == "Algebra" and inputs.total_days == 3
    assert inputs.language == "Italian"


@pytest.mark.parametrize("body", [
    {"topic": "A", "total_days": 3, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 0, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 61, "minutes_per_day": 30, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 5, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 481, "level": "beginner"},
    {"topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": "expert"},
])
def test_validate_inputs_rejects_what_the_cli_rejects(body):
    with pytest.raises(service.ValidationError):
        service.validate_inputs(body, CFG)


@pytest.mark.parametrize("raw, normalised", [
    ("Beginner", "beginner"),
    (" INTERMEDIATE ", "intermediate"),
])
def test_validate_inputs_accepts_and_normalises_level_like_the_cli(raw, normalised):
    inputs = service.validate_inputs(
        {"topic": "Algebra", "total_days": 3, "minutes_per_day": 30, "level": raw}, CFG)
    assert inputs.level == normalised


def test_public_lesson_hides_the_answers_until_they_are_given():
    public = service.public_lesson(LESSON)
    assert public["answered"] is False
    assert all("answer" not in q for q in public["quiz"])
    assert public["exercises"] == LESSON["exercises"]

    answered = service.public_lesson({**LESSON, "answers": [1, 0]})
    assert answered["answered"] is True
    assert [q["answer"] for q in answered["quiz"]] == [1, 3]
    assert answered["answers"] == [1, 0]
    assert answered["result"] == service.grade_quiz(LESSON, [1, 0])


def test_public_lesson_adds_paragraphs_without_touching_explanation():
    public = service.public_lesson(LESSON)
    assert public["explanation"] == LESSON["explanation"]
    assert public["paragraphs"] == service.explanation_paragraphs(LESSON["explanation"])


def test_explanation_paragraphs_passes_a_blank_line_text_through_unchanged():
    text = "Prima parte del discorso.\n\nSeconda parte, con più dettagli.\n\nTerza e ultima parte."
    assert service.explanation_paragraphs(text) == [
        "Prima parte del discorso.",
        "Seconda parte, con più dettagli.",
        "Terza e ultima parte.",
    ]


def test_explanation_paragraphs_splits_on_single_newlines_when_there_is_no_blank_line():
    text = "Prima riga.\nSeconda riga.\nTerza riga."
    assert service.explanation_paragraphs(text) == ["Prima riga.", "Seconda riga.", "Terza riga."]


def test_explanation_paragraphs_breaks_before_an_inline_enumerator():
    text = (
        "Oggi vediamo i tre strumenti principali: Diaframma, Tempi di scatto e ISO. "
        "1. Il Diaframma (Apertura): controlla la quantità di luce che entra. "
        "2. Il Tempo di Scatto: controlla per quanto tempo entra la luce. "
        "3. L'ISO: controlla la sensibilità del sensore."
    )
    assert service.explanation_paragraphs(text) == [
        "Oggi vediamo i tre strumenti principali: Diaframma, Tempi di scatto e ISO.",
        "1. Il Diaframma (Apertura): controlla la quantità di luce che entra.",
        "2. Il Tempo di Scatto: controlla per quanto tempo entra la luce.",
        "3. L'ISO: controlla la sensibilità del sensore.",
    ]


def test_explanation_paragraphs_groups_sentences_when_there_is_no_enumerator():
    text = " ".join(f"Frase numero {i}." for i in range(1, 8))
    paragraphs = service.explanation_paragraphs(text)
    assert paragraphs == [
        "Frase numero 1. Frase numero 2. Frase numero 3.",
        "Frase numero 4. Frase numero 5. Frase numero 6.",
        "Frase numero 7.",
    ]


@pytest.mark.parametrize("value", ["", "   ", None, 42, ["Testo"], {}])
def test_explanation_paragraphs_never_throws_and_returns_empty_for_bad_input(value):
    assert service.explanation_paragraphs(value) == []


def test_grade_quiz_counts_and_explains_every_question():
    graded = service.grade_quiz(LESSON, [1, 0])
    assert graded["score"] == 1 and graded["total"] == 2
    assert graded["corrections"] == [
        {"index": 0, "chosen": 1, "correct": 1, "ok": True},
        {"index": 1, "chosen": 0, "correct": 3, "ok": False},
    ]


def test_grade_quiz_treats_a_skipped_answer_as_wrong():
    graded = service.grade_quiz(LESSON, [None, 3])
    assert graded["score"] == 1
    assert graded["corrections"][0] == {"index": 0, "chosen": None, "correct": 1, "ok": False}


def test_grade_quiz_pads_a_short_answer_list():
    assert service.grade_quiz(LESSON, [])["score"] == 0
    assert service.grade_quiz(LESSON, [])["corrections"][1]["chosen"] is None


def test_submit_quiz_saves_the_answers_and_the_score(storage):
    result = service.submit_quiz(storage, 1, [1, 3])
    assert result == {"score": 2, "total": 2, "corrections": [
        {"index": 0, "chosen": 1, "correct": 1, "ok": True},
        {"index": 1, "chosen": 3, "correct": 3, "ok": True}]}
    assert storage.load_lesson(1)["answers"] == [1, 3]
    assert storage.load_plan()["progress"]["1"] == {"score": 2, "total": 2}


def test_submit_quiz_overwrites_a_previous_attempt(storage):
    service.submit_quiz(storage, 1, [0, 0])
    service.submit_quiz(storage, 1, [1, 3])
    assert storage.load_plan()["progress"]["1"]["score"] == 2
    assert storage.load_lesson(1)["answers"] == [1, 3]


def test_submit_quiz_without_a_lesson_is_an_error(storage):
    with pytest.raises(service.ValidationError):
        service.submit_quiz(storage, 2, [0])


@pytest.mark.parametrize("answers", [[], [1], [1, 3, 0]])
def test_submit_quiz_rejects_an_answers_list_of_the_wrong_length(storage, answers):
    # LESSON has exactly two questions.
    with pytest.raises(service.ValidationError):
        service.submit_quiz(storage, 1, answers)
    # Nothing was written: a rejected submission must not grade, save or record anything.
    assert "answers" not in storage.load_lesson(1)
    assert not (storage.load_plan().get("progress") or {})


def test_complete_day_advances_and_records_the_date(storage):
    plan = service.complete_day(storage, 1, today=date(2026, 9, 4))
    assert plan["current_day"] == 2
    assert plan["progress"]["1"]["completed_on"] == "2026-09-04"
    assert storage.load_plan()["current_day"] == 2


def test_complete_day_is_idempotent(storage):
    service.complete_day(storage, 1, today=date(2026, 9, 4))
    plan = service.complete_day(storage, 1, today=date(2026, 9, 5))
    assert plan["current_day"] == 2
    assert plan["progress"]["1"]["completed_on"] == "2026-09-04"


@pytest.mark.parametrize("day", [9, 0, -1])
def test_complete_day_rejects_a_day_outside_the_plan(storage, day):
    with pytest.raises(service.ValidationError):
        service.complete_day(storage, day, today=date(2026, 9, 4))


def test_complete_day_rejects_an_unusable_plan_file(storage):
    storage.save_plan({})  # a dict, but not shaped like a plan
    with pytest.raises(service.ValidationError):
        service.complete_day(storage, 1, today=date(2026, 9, 4))


def test_complete_day_tolerates_a_plan_missing_current_day(storage):
    plan = storage.load_plan()
    del plan["current_day"]
    storage.save_plan(plan)
    result = service.complete_day(storage, 1, today=date(2026, 9, 4))
    assert result["current_day"] == 2  # missing current_day defaults to 1, so day 1 still advances
    assert result["progress"]["1"]["completed_on"] == "2026-09-04"


def test_complete_day_tolerates_the_plan_file_disappearing_mid_call(storage):
    # record_progress returns None when the plan is gone by the time it re-reads the file
    # (e.g. deleted from another tab between the two reads inside complete_day).
    with patch.object(service, "usable_plan", return_value=dict(PLAN)):
        with patch.object(storage, "record_progress", return_value=None):
            with pytest.raises(service.ValidationError):
                service.complete_day(storage, 1, today=date(2026, 9, 4))


def test_usable_plan_rejects_a_days_list_shorter_than_total_days(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_plan({**PLAN, "total_days": 3, "days": PLAN["days"][:1]})
    assert service.usable_plan(s) is None


def test_streak_counts_consecutive_days_up_to_today():
    plan = {**PLAN, "progress": {"1": {"completed_on": "2026-09-02"},
                                 "2": {"completed_on": "2026-09-03"}}}
    assert service.streak(plan, date(2026, 9, 3)) == 2
    assert service.streak(plan, date(2026, 9, 4)) == 2   # yesterday still counts
    assert service.streak(plan, date(2026, 9, 5)) == 0   # the chain is broken
    assert service.streak({**PLAN, "progress": {}}, date(2026, 9, 5)) == 0


def test_streak_ignores_an_unparseable_date_and_collapses_a_duplicate_one():
    plan = {**PLAN, "progress": {
        "1": {"completed_on": "not-a-date"},
        "2": {"completed_on": "2026-09-03"},
        "3": {"completed_on": "2026-09-03"},  # same date recorded for a different day
    }}
    assert service.streak(plan, date(2026, 9, 3)) == 1


def test_plan_summary_reports_what_the_home_screen_needs():
    plan = {**PLAN, "current_day": 3, "progress": {"1": {"completed_on": "2026-09-03", "score": 2, "total": 2},
                                                   "2": {"completed_on": "2026-09-04"}}}
    assert service.plan_summary(plan, date(2026, 9, 4)) == {
        "topic": "Algebra", "current_day": 3, "total_days": 3, "completed": 2, "streak": 2}


def test_app_state_without_a_plan(tmp_path):
    state = service.app_state(CFG, JsonStorage(tmp_path), {}, runner=None)
    assert state["has_plan"] is False
    assert state["interrupted_build"] is None
    assert state["plan_summary"] is None
    assert state["config"] == {"model": "test-model", "backend": "ollama",
                               "language": "Italian", "search_enabled": False}


def test_app_state_reports_an_interrupted_build_and_never_the_api_key(tmp_path):
    storage = JsonStorage(tmp_path)
    storage.build_store().save("00_inputs", {
        "topic": "Algebra", "total_days": 3, "minutes_per_day": 30,
        "level": "beginner", "language": "Italian", "status": "in_progress"})
    state = service.app_state(CFG, storage, {service.ENV_KEY: "secret"}, runner=None)
    assert state["interrupted_build"] == {"topic": "Algebra", "total_days": 3,
                                          "minutes_per_day": 30, "level": "beginner"}
    assert state["config"]["search_enabled"] is True
    assert "secret" not in str(state)
