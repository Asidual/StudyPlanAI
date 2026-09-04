"""Prompt templates (demo/prompts/*.txt, str.format style; literal braces are doubled)."""

import string
from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "prompts"


def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8")


def prompt_fields(name: str) -> set[str]:
    """The placeholder names a template expects (used by tests to render every prompt)."""
    return {field for _, field, _, _ in string.Formatter().parse(load_prompt(name)) if field}
