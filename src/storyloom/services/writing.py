"""Writing prompt construction independent of the selected provider."""


def writing_messages(mode: str, text: str, instruction: str) -> list[dict[str, str]]:
    if mode == "continue":
        task = "Continue the supplied story naturally. Return only the new prose, without repeating the source."
    else:
        task = "Rewrite the supplied passage according to the instruction. Return only the rewritten passage."
    user = f"{task}\n\nAdditional instruction: {instruction or 'None.'}\n\nSource:\n{text}"
    return [
        {
            "role": "system",
            "content": "You are a careful creative-writing assistant. Preserve the source language and avoid commentary.",
        },
        {"role": "user", "content": user},
    ]
