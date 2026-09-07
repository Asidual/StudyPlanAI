"""Tests for storage.json_store and storage.config (all on tmp_path)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage.config import load_config  # noqa: E402
from storage.json_store import ARTIFACT_NAMES, BuildStore, JsonStorage, _write_json  # noqa: E402

PLAN = {"topic": "X", "total_days": 2, "current_day": 1, "days": [{"day": 1, "title": "a"}, {"day": 2, "title": "b"}]}


def test_artifact_names_are_ordered_and_numbered():
    assert ARTIFACT_NAMES == ("00_inputs", "01_queries", "02_sources", "03_curriculum", "04_schedule", "05_review", "06_repair")


def test_plan_roundtrip(tmp_path):
    s = JsonStorage(tmp_path)
    assert not s.plan_exists()
    assert s.load_plan() is None
    s.save_plan(PLAN)
    assert s.plan_exists()
    assert s.load_plan() == PLAN
    assert json.loads(s.plan_file.read_text(encoding="utf-8")) == PLAN
    s.delete_plan()
    assert not s.plan_exists()
    s.delete_plan()  # idempotent


def test_lessons_roundtrip_and_clear(tmp_path):
    s = JsonStorage(tmp_path)
    assert s.load_lesson(1) is None
    s.save_lesson(1, {"title": "Lezione"})
    assert (tmp_path / "lessons" / "day_01.json").exists()
    assert s.load_lesson(1) == {"title": "Lezione"}
    s.clear_lessons()
    assert s.load_lesson(1) is None
    s.clear_lessons()  # idempotent


def test_build_store_save_load_and_missing(tmp_path):
    b = BuildStore(tmp_path / "plan_build")
    assert b.load("00_inputs") is None
    assert b.status() is None
    b.save("00_inputs", {"topic": "X", "status": "in_progress"})
    assert b.path("00_inputs") == tmp_path / "plan_build" / "00_inputs.json"
    assert b.load("00_inputs") == {"topic": "X", "status": "in_progress"}
    assert b.status() == "in_progress"
    b.mark_complete()
    assert b.status() == "complete"
    assert b.load("00_inputs")["topic"] == "X"


def test_build_store_unknown_name_rejected(tmp_path):
    b = BuildStore(tmp_path / "plan_build")
    with pytest.raises(ValueError):
        b.save("99_bogus", {})
    with pytest.raises(ValueError):
        b.load("99_bogus")


def test_build_store_corrupt_file_loads_as_none(tmp_path):
    b = BuildStore(tmp_path / "plan_build")
    b.save("03_curriculum", {"modules": []})
    b.path("03_curriculum").write_text("{not json", encoding="utf-8")
    assert b.load("03_curriculum") is None


def test_build_store_delete_from_removes_that_and_later(tmp_path):
    b = BuildStore(tmp_path / "plan_build")
    for name in ARTIFACT_NAMES:
        b.save(name, {"name": name})
    b.delete_from("03_curriculum")
    assert b.load("02_sources") == {"name": "02_sources"}
    for name in ("03_curriculum", "04_schedule", "05_review", "06_repair"):
        assert b.load(name) is None
    b.delete_from("06_repair")  # nothing left, no error


def test_build_store_wipe(tmp_path):
    b = BuildStore(tmp_path / "plan_build")
    b.save("00_inputs", {"status": "in_progress"})
    b.wipe()
    assert not (tmp_path / "plan_build").exists()
    b.wipe()  # idempotent
    assert b.status() is None


def test_json_storage_build_store_lives_under_data_dir(tmp_path):
    s = JsonStorage(tmp_path)
    assert s.build_store().path("00_inputs") == tmp_path / "plan_build" / "00_inputs.json"


def test_record_progress_creates_and_merges_the_entry(tmp_path):
    s = JsonStorage(tmp_path)
    assert s.record_progress(1, {"score": 3}) is None  # no plan yet
    s.save_plan(PLAN)
    plan = s.record_progress(1, {"score": 3, "total": 4})
    assert plan["progress"] == {"1": {"score": 3, "total": 4}}
    plan = s.record_progress(1, {"completed_on": "2026-09-04"})
    assert plan["progress"]["1"] == {"score": 3, "total": 4, "completed_on": "2026-09-04"}
    assert s.load_plan()["progress"]["1"]["score"] == 3
    assert "progress" not in PLAN  # the module-level fixture was not mutated


def test_save_answers_writes_into_the_lesson_file(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_answers(1, [0, 1])  # no lesson yet, no error
    s.save_lesson(1, {"day": 1, "quiz": []})
    s.save_answers(1, [0, 1, None])
    assert s.load_lesson(1)["answers"] == [0, 1, None]


def test_append_exercises_creates_the_key_then_adds_to_it(tmp_path):
    s = JsonStorage(tmp_path)
    s.save_lesson(1, {"day": 1, "exercises": [{"question": "q0", "solution": "s0"}]})
    s.append_exercises(1, [{"question": "q1", "solution": "s1"}])
    s.append_exercises(1, [{"question": "q2", "solution": "s2"}])
    lesson = s.load_lesson(1)
    assert [e["question"] for e in lesson["extra_exercises"]] == ["q1", "q2"]
    assert [e["question"] for e in lesson["exercises"]] == ["q0"]


def test_append_exercises_returns_none_when_there_is_no_lesson(tmp_path):
    assert JsonStorage(tmp_path).append_exercises(4, [{"question": "q", "solution": "s"}]) is None


def test_load_config_copies_example_when_missing(tmp_path, capsys):
    example = tmp_path / "config.example.json"
    example.write_text('{"backend": "ollama", "model": "m"}', encoding="utf-8")
    target = tmp_path / "config.json"
    cfg = load_config(config_file=target, example=example)
    assert cfg == {"backend": "ollama", "model": "m"}
    assert target.exists()
    assert "[info] Created config.json" in capsys.readouterr().out
    # second call reads the existing file silently
    target.write_text('{"backend": "lmstudio", "model": "m2"}', encoding="utf-8")
    assert load_config(config_file=target, example=example)["backend"] == "lmstudio"
    assert capsys.readouterr().out == ""


def test_write_json_replaces_the_file_in_one_step(tmp_path):
    path = tmp_path / "plan.json"
    _write_json(path, {"topic": "Algebra"})
    _write_json(path, {"topic": "Regex"})
    assert json.loads(path.read_text(encoding="utf-8")) == {"topic": "Regex"}
    assert list(tmp_path.glob("*.tmp")) == []


def test_write_json_leaves_the_previous_file_intact_when_serialising_fails(tmp_path):
    """A half-written plan.json reads back as 'no plan at all', so the old one must survive."""
    path = tmp_path / "plan.json"
    _write_json(path, {"topic": "Algebra"})
    with pytest.raises(TypeError):
        _write_json(path, {"topic": object()})
    assert json.loads(path.read_text(encoding="utf-8")) == {"topic": "Algebra"}
    assert list(tmp_path.glob("*.tmp")) == []
