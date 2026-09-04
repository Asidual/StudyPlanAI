"""Tests for core.prompts: template loading and format-safety of every prompt file."""

import string
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.prompts import PROMPTS_DIR, load_prompt, prompt_fields  # noqa: E402


def test_prompts_dir_points_at_demo_prompts():
    assert PROMPTS_DIR == Path(__file__).resolve().parents[1] / "prompts"
    assert (PROMPTS_DIR / "lesson.txt").exists()


def test_load_prompt_reads_text():
    assert "Respond with ONLY a JSON object" in load_prompt("lesson")


def test_prompt_fields_lists_placeholders():
    assert {"topic", "level", "day", "title"} <= prompt_fields("lesson")


@pytest.mark.parametrize("name", [p.stem for p in sorted(PROMPTS_DIR.glob("*.txt"))])
def test_every_prompt_formats_with_dummy_values(name):
    """An undoubled '{' in a prompt file raises here instead of at model time."""
    template = load_prompt(name)
    values = {field: "x" for field in prompt_fields(name)}
    rendered = template.format(**values)
    assert "{{" not in rendered and "}}" not in rendered  # doubled braces were unescaped
    assert "x" in rendered
