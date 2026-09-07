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


def test_extract_json_keeps_latex_whose_command_starts_with_a_json_escape_letter():
    """A model that forgets to double a backslash must not have its formula silently eaten.

    \\t, \\b, \\f and \\r are valid JSON escapes, so json.loads turns "$\\theta$" into a TAB
    followed by "heta" instead of failing the way "$\\mathbb{R}$" does.
    """
    reply = r'{"explanation": "un angolo $\theta$ e $\frac{1}{2}$ e $\beta$ e $\rightarrow$"}'
    out = extract_json(reply)["explanation"]
    assert out == r"un angolo $\theta$ e $\frac{1}{2}$ e $\beta$ e $\rightarrow$"
    assert not any(c in out for c in "\t\b\f\r")


def test_extract_json_leaves_a_correctly_escaped_reply_alone():
    reply = r'{"explanation": "un angolo $\\theta$"}'
    assert extract_json(reply)["explanation"] == r"un angolo $\theta$"


def test_extract_json_still_honours_real_newlines():
    r"""\n before a letter is a real line break here - every list item starts with one."""
    reply = '{"explanation": "prima riga\\nseconda riga\\n\\nnuovo capoverso"}'
    assert extract_json(reply)["explanation"] == "prima riga\nseconda riga\n\nnuovo capoverso"


def test_extract_json_leaves_a_tab_that_cannot_be_a_latex_command_alone():
    r"""The repair only fires when a letter follows, so a tab before a space stays a tab."""
    reply = '{"explanation": "colonna\\t 2"}'
    assert extract_json(reply)["explanation"] == "colonna\t 2"


def test_extract_json_repairs_inside_nested_values_too():
    reply = r'{"quiz": [{"options": ["$\theta$", "$\times$"]}]}'
    assert extract_json(reply)["quiz"][0]["options"] == [r"$\theta$", r"$\times$"]


def test_extract_json_still_raises_on_an_invalid_escape_it_cannot_repair():
    """\\m is not in the repair set, so this stays the loud failure it already was."""
    with pytest.raises(ModelOutputError):
        extract_json(r'{"explanation": "lo spazio $\mathbb{R}^n$"}')


def test_extract_json_repairs_display_math_too():
    r"""Two of the six corruptions observed on 2026-09-07 were inside $$...$$."""
    reply = r'{"explanation": "formule:\n\n$$x = \text{cos}(\theta)$$"}'
    out = extract_json(reply)["explanation"]
    assert out == "formule:\n\n$$x = \\text{cos}(\\theta)$$"
    assert "\t" not in out


def test_extract_json_repairs_regardless_of_unbalanced_dollars():
    reply = r'{"explanation": "costa 5$ e $\theta$ vale"}'
    out = extract_json(reply)["explanation"]
    assert out == r"costa 5$ e $\theta$ vale"


def test_extract_json_tolerates_latex_in_the_prose_before_the_object():
    r"""The repair inserts characters, so `start` must be found in the repaired text, not before it."""
    reply = r'Ecco il JSON per \theta: {"explanation": "ok"}'
    assert extract_json(reply) == {"explanation": "ok"}
