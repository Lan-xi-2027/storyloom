"""Writing prompt construction independent of the selected provider."""

from __future__ import annotations

from typing import Any

from storyloom.services.characters import character_context


def writing_messages(
    mode: str,
    text: str,
    instruction: str,
    characters: list[dict[str, Any]] | None = None,
) -> list[dict[str, str]]:
    if mode == "continue":
        task = "Continue the supplied story naturally. Return only the new prose, without repeating the source."
    else:
        task = "Rewrite the supplied passage according to the instruction. Return only the rewritten passage."
    user = f"{task}\n\nAdditional instruction: {instruction or 'None.'}\n\nSource:\n{text}"
    profiles = character_context(characters)
    if profiles:
        user = (
            f"{task}\n\nAdditional instruction: {instruction or 'None.'}\n\n"
            f"{profiles}\n\nSource:\n{text}"
        )
    system = (
        "You are a careful creative-writing assistant. Preserve the source language and "
        "avoid commentary."
    )
    if profiles:
        system += " Follow the supplied character profiles and keep their details consistent."
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
