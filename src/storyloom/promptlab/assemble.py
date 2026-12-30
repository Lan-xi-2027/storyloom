"""Assemble weighted prompt tags without destroying (tag:1.2) syntax."""

from __future__ import annotations

import re

_WEIGHT = re.compile(r"^\(\s*(.*?)\s*:\s*([0-9]+(?:\.[0-9]+)?)\s*\)$")


def split_tags(value: str) -> list[str]:
    """Split on commas, retaining commas inside (), [], and {} groups."""
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    pairs = {")": "(", "]": "[", "}": "{"}
    for char in value:
        if char in "([{":
            depth += 1
        elif char in pairs:
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            part = "".join(current).strip()
            if part:
                parts.append(part)
            current = []
        else:
            current.append(char)
    part = "".join(current).strip()
    if part:
        parts.append(part)
    return parts


def canonical_tag(tag: str) -> str:
    normalized = re.sub(r"\s+", " ", tag.strip().lower())
    weighted = _WEIGHT.match(normalized)
    return weighted.group(1).strip() if weighted else normalized


def deduplicate_tags(*values: str) -> str:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        for tag in split_tags(value):
            key = canonical_tag(tag)
            if key not in seen:
                seen.add(key)
                result.append(tag)
    return ", ".join(result)


def assemble_positive(style_en: str, positive_en: str) -> str:
    return deduplicate_tags(style_en, positive_en)


def approximate_token_count(prompt: str) -> int:
    """Conservative approximation for warning only; never truncates prompts."""
    return len(split_tags(prompt)) + len(re.findall(r"\b[\w'-]+\b", prompt))


def token_warning(prompt: str, threshold: int) -> bool:
    return approximate_token_count(prompt) > threshold
