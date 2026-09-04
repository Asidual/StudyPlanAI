"""Tests for the model-independent parts of demo.py (JSON parsing, retry).

Run from the repo root:  .venv/Scripts/python.exe -m pytest demo/tests
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import demo  # noqa: E402

LESSON = {"title": "Reti neurali", "key_points": ["a", "b"], "exercises": [{"question": "q", "solution": "s"}]}
LESSON_TEXT = '{"title": "Reti neurali", "key_points": ["a", "b"], "exercises": [{"question": "q", "solution": "s"}]}'
CFG = {"backend": "ollama", "model": "test-model", "ollama_url": "http://localhost:11434"}


def fake_response(content: str) -> MagicMock:
    """Minimal stand-in for a requests.Response from Ollama's /api/chat."""
    r = MagicMock()
    r.raise_for_status.return_value = None
    r.json.return_value = {"message": {"role": "assistant", "content": content}}
    return r


# --- extract_json ----------------------------------------------------------

def test_valid_json():
    assert demo.extract_json(LESSON_TEXT) == LESSON


def test_json_inside_markdown_fences():
    text = f"```json\n{LESSON_TEXT}\n```"
    assert demo.extract_json(text) == LESSON


def test_json_surrounded_by_prose():
    text = f"Sure, here is the lesson:\n{LESSON_TEXT}\nLet me know if you need more."
    assert demo.extract_json(text) == LESSON


def test_truncated_output_raises_clear_error():
    truncated = '{"title": "Reti neurali", "exercises": [{"question": "q"}],'
    with pytest.raises(demo.ModelOutputError) as exc:
        demo.extract_json(truncated)
    msg = str(exc.value)
    assert "truncated" in msg
    assert "num_ctx" in msg


def test_no_json_at_all_raises():
    with pytest.raises(demo.ModelOutputError, match="No JSON object found"):
        demo.extract_json("I cannot help with that.")


# --- call_model retry ------------------------------------------------------

def test_retry_succeeds_on_second_attempt(capsys):
    truncated = '{"title": "Reti neurali", "key_points": ["a",'
    with patch.object(demo.requests, "post", side_effect=[fake_response(truncated), fake_response(LESSON_TEXT)]) as post:
        assert demo.call_model(CFG, "prompt") == LESSON
    assert post.call_count == 2
    assert "[warn]" in capsys.readouterr().out
    # Both attempts send the same prompt with thinking disabled.
    for call in post.call_args_list:
        payload = call.kwargs["json"]
        assert payload["think"] is False
        assert payload["messages"][1]["content"] == "prompt"


def test_retry_gives_up_after_two_failures():
    truncated = '{"title": "Reti neurali", "key_points": ["a",'
    with patch.object(demo.requests, "post", side_effect=[fake_response(truncated), fake_response(truncated)]) as post:
        with pytest.raises(demo.ModelOutputError, match="truncated"):
            demo.call_model(CFG, "prompt")
    assert post.call_count == 2
