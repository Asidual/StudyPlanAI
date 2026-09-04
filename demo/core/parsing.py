"""Parsing of model output. The model is untrusted: everything goes through extract_json()."""

import json
import re


class ModelOutputError(ValueError):
    """The model reply could not be parsed as JSON (missing, malformed or truncated)."""


TRUNCATED_HINT = (
    "Model output looks truncated: the JSON object was never closed. "
    "Raise num_ctx in config.json or use fewer minutes per day."
)


def extract_json(text: str) -> dict:
    """Parse JSON from the model output, tolerating markdown fences or prose around it."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE)
    start = text.find("{")
    if start == -1:
        raise ModelOutputError(f"No JSON object found in model output:\n{text[:500]}")
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError as e:
        if text.count("{") > text.count("}"):
            raise ModelOutputError(f"{TRUNCATED_HINT}\nOutput ends with: ...{text[-200:]}") from e
        raise ModelOutputError(f"Model output is not valid JSON ({e}):\n{text[:500]}") from e
    return obj
