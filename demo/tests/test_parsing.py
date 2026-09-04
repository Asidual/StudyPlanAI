"""Tests for core.parsing (JSON extraction from model output).

Run from the repo root:  .venv/Scripts/python.exe -m pytest demo/tests
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.parsing import ModelOutputError, extract_json  # noqa: E402

LESSON = {"title": "Reti neurali", "key_points": ["a", "b"], "exercises": [{"question": "q", "solution": "s"}]}
LESSON_TEXT = '{"title": "Reti neurali", "key_points": ["a", "b"], "exercises": [{"question": "q", "solution": "s"}]}'


def test_valid_json():
    assert extract_json(LESSON_TEXT) == LESSON


def test_json_inside_markdown_fences():
    assert extract_json(f"```json\n{LESSON_TEXT}\n```") == LESSON


def test_json_surrounded_by_prose():
    text = f"Sure, here is the lesson:\n{LESSON_TEXT}\nLet me know if you need more."
    assert extract_json(text) == LESSON


def test_truncated_output_raises_clear_error():
    truncated = '{"title": "Reti neurali", "exercises": [{"question": "q"}],'
    with pytest.raises(ModelOutputError) as exc:
        extract_json(truncated)
    msg = str(exc.value)
    assert "truncated" in msg
    assert "num_ctx" in msg


def test_no_json_at_all_raises():
    with pytest.raises(ModelOutputError, match="No JSON object found"):
        extract_json("I cannot help with that.")
