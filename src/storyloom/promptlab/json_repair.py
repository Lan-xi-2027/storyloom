"""Conservative extraction and repair for model-produced JSON."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")
_SMART_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})  # noqa: RUF001


def extract_json(text: str) -> str:
    stripped = _FENCE.sub("", text.strip()).strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    start = stripped.find("{")
    if start < 0:
        raise ValueError("No JSON object found in the model response.")
    depth = 0
    in_string = False
    escaped = False
    for index in range(start, len(stripped)):
        char = stripped[index]
        if escaped:
            escaped = False
            continue
        if char == "\\" and in_string:
            escaped = True
            continue
        if char == '"':
            in_string = not in_string
        elif not in_string:
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return stripped[start : index + 1]
    raise ValueError("The JSON object is incomplete.")


def repair_json(text: str) -> dict[str, Any]:
    candidate = extract_json(text).translate(_SMART_QUOTES)
    try:
        result = json.loads(candidate)
    except json.JSONDecodeError:
        candidate = _TRAILING_COMMA.sub(r"\1", candidate)
        try:
            result = json.loads(candidate)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid model JSON: {exc.msg} at line {exc.lineno}.") from exc
    if not isinstance(result, dict):
        raise ValueError("The model response must be a JSON object.")
    return result
