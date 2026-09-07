"""Parsing of model output. The model is untrusted: everything goes through extract_json()."""

import json
import re


class ModelOutputError(ValueError):
    """The model reply could not be parsed as JSON (missing, malformed or truncated)."""


TRUNCATED_HINT = (
    "Model output looks truncated: the JSON object was never closed. "
    "Raise num_ctx in config.json or use fewer minutes per day."
)


# \t, \b, \f and \r are valid JSON escapes, so a model that writes "$\theta$" instead of
# "$\\theta$" does not produce a parse error the way "$\mathbb{R}$" does - json.loads quietly
# hands back a TAB and the formula is gone. Since the lesson prompt asks for LaTeX everywhere,
# that covers \theta, \text, \times, \frac, \beta, \rightarrow and much else besides.
# A control character followed immediately by a letter is never what a lesson meant *inside a
# formula*, so the backslash is restored there. \n is excluded on purpose: a newline before a
# letter is an ordinary line break here, one per list item, so it cannot be told apart from
# \neq and is left alone.
_LONE_LATEX_ESCAPE = re.compile(r'(?<!\\)((?:\\\\)*)\\([tbfr])(?=[A-Za-z])')


def repair_lone_backslashes(text: str) -> str:
    """Double a backslash the model left single before a LaTeX command json.loads would swallow.

    Only text between a pair of "$" is touched: that is where this app's prompts put LaTeX
    formulas. Outside of "$...$" the same escape letters are genuinely ambiguous - a real tab
    or carriage return followed by an ordinary word is legitimate prose - so it is left alone.
    """
    parts = text.split("$")
    for i in range(1, len(parts), 2):
        parts[i] = _LONE_LATEX_ESCAPE.sub(lambda m: f"{m.group(1)}\\\\{m.group(2)}", parts[i])
    return "$".join(parts)


def extract_json(text: str) -> dict:
    """Parse JSON from the model output, tolerating markdown fences or prose around it."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start = text.find("{")
    if start == -1:
        raise ModelOutputError(f"No JSON object found in model output:\n{text[:500]}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(repair_lone_backslashes(text), start)
    except json.JSONDecodeError as e:
        if text.count("{") > text.count("}"):
            raise ModelOutputError(f"{TRUNCATED_HINT}\nOutput ends with: ...{text[-200:]}") from e
        raise ModelOutputError(f"Model output is not valid JSON ({e}):\n{text[:500]}") from e
    return obj
