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


def _salvage_incomplete(text: str) -> dict[str, Any] | None:
    """Close a response cut off mid-object, keeping every complete member.

    Returns None when no prefix of the response forms a JSON object.
    """
    stripped = _FENCE.sub("", text.strip()).strip().translate(_SMART_QUOTES)
    start = stripped.find("{")
    if start < 0:
        return None
    body = stripped[start:]
    stack: list[str] = []
    in_string = False
    escaped = False
    snapshots: list[tuple[int, bool, tuple[str, ...]]] = []
    for index, char in enumerate(body):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char == "{":
            stack.append("}")
        elif char == "[":
            stack.append("]")
        elif char in ",}]":
            if char in "}]":
                if not stack or stack[-1] != char:
                    break
                stack.pop()
            snapshots.append((index, char == ",", tuple(stack)))
    captured: dict[str, Any] | None = None
    for index, drop_char, remaining in reversed(snapshots):
        prefix = body[:index] if drop_char else body[: index + 1]
        candidate = prefix.rstrip()
        if candidate.endswith(","):
            candidate = candidate[:-1]
        candidate = _TRAILING_COMMA.sub(r"\1", candidate + "".join(reversed(remaining)))
        try:
            result = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(result, dict):
            captured = result
            break
    return captured


def repair_json(text: str) -> dict[str, Any]:
    try:
        candidate = extract_json(text).translate(_SMART_QUOTES)
    except ValueError:
        salvaged = _salvage_incomplete(text)
        if salvaged is None:
            raise
        return salvaged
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
