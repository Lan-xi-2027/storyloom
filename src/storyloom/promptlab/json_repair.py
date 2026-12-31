"""Conservative extraction and repair for model-produced JSON."""

from __future__ import annotations

import json
import re
from typing import Any

_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)
_TRAILING_COMMA = re.compile(r",\s*([}\]])")
_SMART_QUOTES = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})  # noqa: RUF001


def extract_json(text: str) -> str:
    raw = "" if text is None else str(text)
    stripped = _FENCE.sub("", raw.strip()).strip()
    if not stripped:
        raise ValueError(
            "The model returned an empty response instead of a JSON object "
            "(the output budget may have been exhausted by reasoning)."
        )
    if stripped.startswith("{") and stripped.endswith("}"):
        return stripped
    start = stripped.find("{")
    if start < 0:
        raise ValueError("The model response did not contain any JSON object.")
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
    raise ValueError("The JSON object in the model response is incomplete (it was cut off).")


def _salvage_incomplete(text: str) -> dict[str, Any] | None:
    """Close a response cut off mid-object, keeping every complete member.

    Returns None when no prefix of the response forms a JSON object.
    """
    stripped = _FENCE.sub("", text.strip()).strip()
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


def _parse_object(candidate: str) -> dict[str, Any]:
    fixed = _TRAILING_COMMA.sub(r"\1", candidate)
    result = json.loads(fixed)
    if not isinstance(result, dict):
        raise ValueError("The model response must be a JSON object.")
    return result


def repair_json(text: str) -> dict[str, Any]:
    raw = "" if text is None else str(text)
    try:
        candidate = extract_json(raw)
    except ValueError:
        salvaged = None
        for variant in (raw, raw.translate(_SMART_QUOTES)):
            salvaged = _salvage_incomplete(variant)
            if salvaged is not None:
                return salvaged
        raise
    # Parse the model's text exactly as written first: valid JSON may contain
    # curly Chinese quotes inside string values, and rewriting them into ASCII
    # double quotes would corrupt those strings.  The smart-quote swap is only
    # a fallback for replies that use curly quotes as structural delimiters.
    errors: list[json.JSONDecodeError] = []
    for variant in (candidate, candidate.translate(_SMART_QUOTES)):
        try:
            return _parse_object(variant)
        except json.JSONDecodeError as exc:
            errors.append(exc)
    first = errors[0]
    raise ValueError(
        f"The model returned invalid JSON: {first.msg} at line {first.lineno}."
    ) from first
