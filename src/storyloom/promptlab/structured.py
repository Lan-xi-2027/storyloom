"""Helpers for non-streaming model calls that must return one JSON object."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

T = TypeVar("T")

# Keep a failed reply short enough to resend inside the repair request.
REPAIR_REPLY_LIMIT = 30_000
# The one retry may double the output budget, but never beyond this cap.
RETRY_MAX_TOKENS_CAP = 16_384


def chat_options(
    provider: Any,
    *,
    max_tokens: int | None = None,
    timeout_seconds: int | None = None,
    json_mode: bool = True,
) -> dict[str, Any]:
    """Build non-streaming options that the provider's ``chat`` accepts.

    Extra keyword arguments are only passed when the signature declares them, so
    simple test providers and providers without JSON mode keep working unchanged.
    """
    try:
        parameters = inspect.signature(provider.chat).parameters
    except (TypeError, ValueError):
        parameters = {}
    config = getattr(provider, "config", None)
    options: dict[str, Any] = {"stream": False}
    if max_tokens is not None and "max_tokens" in parameters:
        configured = int(getattr(config, "max_tokens", 0) or 0)
        options["max_tokens"] = max(int(max_tokens), configured)
    if timeout_seconds is not None and "timeout" in parameters:
        configured_timeout = int(getattr(config, "timeout_seconds", 0) or 0)
        options["timeout"] = max(int(timeout_seconds), configured_timeout)
    if json_mode and "json_mode" in parameters:
        options["json_mode"] = True
    return options


async def chat_text(provider: Any, messages: Sequence[dict[str, str]], **options: Any) -> str:
    """Run one non-streaming call and flatten either a string or a token stream."""
    result = await provider.chat(list(messages), **options)
    if isinstance(result, str):
        return result
    chunks: list[str] = []
    async for token in result:
        chunks.append(str(token))
    return "".join(chunks)


def retry_max_tokens(provider: Any, requested: int | None) -> int | None:
    """Double the effective output budget for the one retry, with a fixed cap."""
    configured = int(getattr(getattr(provider, "config", None), "max_tokens", 0) or 0)
    base = max(int(requested or 0), configured)
    if base <= 0:
        return None
    return min(base * 2, RETRY_MAX_TOKENS_CAP)


def repair_messages(
    messages: Sequence[dict[str, str]],
    reply: str,
    *,
    expectation: str,
    error: BaseException,
    finish_reason: str | None = None,
) -> list[dict[str, str]]:
    """Append the failed reply and a repair instruction for the second attempt."""
    trimmed = (reply or "").strip()[:REPAIR_REPLY_LIMIT]
    if trimmed:
        problem = "Your previous reply was not a valid JSON object."
    else:
        trimmed = "(empty response: the model returned no text)"
        problem = "Your previous reply was empty: no text was returned."
        if finish_reason:
            problem += f" (finish_reason={finish_reason})"
    return [
        *messages,
        {"role": "assistant", "content": trimmed},
        {
            "role": "user",
            "content": (
                f"{problem} {expectation} Reply with exactly one JSON object and nothing else: "
                f"no commentary and no markdown fences. Parser error: {str(error)[:500]}"
            ),
        },
    ]


def _budget_hint(finish_reason: str | None) -> tuple[str, str]:
    if finish_reason == "length":
        return (
            "the response hit the output token limit (finish_reason=length), which usually "
            "means reasoning/thinking content used up the budget",
            "输出额度被耗尽（finish_reason=length），通常是思考内容占满了 token 预算",  # noqa: RUF001
        )
    if finish_reason == "stop":
        return (
            "the model finished its reply normally (finish_reason=stop) but the text was not "
            "valid JSON",
            "模型回复正常结束（finish_reason=stop），但返回的内容不是合法 JSON",  # noqa: RUF001
        )
    if finish_reason:
        return (
            f"the provider stopped the response early (finish_reason={finish_reason})",
            f"服务端提前结束了回复（finish_reason={finish_reason}）",  # noqa: RUF001
        )
    return (
        "reasoning/thinking content may have used up the output budget (finish_reason=length)",
        "可能是思考内容耗尽了输出额度（finish_reason=length）",  # noqa: RUF001
    )


def failure_message(prefix: str, error: BaseException, *, finish_reason: str | None = None) -> str:
    """Build one short bilingual error for the user-facing dialogs."""
    english, chinese = _budget_hint(finish_reason)
    return (
        f"{prefix}: {error}. The model did not return a parseable JSON object after one "
        f"automatic retry; {english}. Please try again later, disable thinking mode, or "
        "switch to a non-reasoning model. "
        f"模型自动重试一次后仍没有返回可解析的 JSON：{chinese}；"  # noqa: RUF001
        "请稍后重试、关闭思考模式，或换用非推理模型。"  # noqa: RUF001
    )


async def chat_json_object(
    provider: Any,
    messages: Sequence[dict[str, str]],
    *,
    parse: Callable[[str], T],
    expectation: str,
    prefix: str,
    max_tokens: int | None = None,
    timeout_seconds: int | None = None,
) -> T:
    """Call once, retry once after an empty/invalid reply, then raise a clear ValueError."""
    first = await chat_text(
        provider,
        messages,
        **chat_options(provider, max_tokens=max_tokens, timeout_seconds=timeout_seconds),
    )
    try:
        return parse(first)
    except ValueError as first_error:
        repair = repair_messages(
            messages,
            first,
            expectation=expectation,
            error=first_error,
            finish_reason=getattr(first, "finish_reason", None),
        )
        retry_budget = retry_max_tokens(provider, max_tokens)
        second = ""
        try:
            second = await chat_text(
                provider,
                repair,
                **chat_options(provider, max_tokens=retry_budget, timeout_seconds=timeout_seconds),
            )
            return parse(second)
        except ValueError as second_error:
            raise ValueError(
                failure_message(
                    prefix,
                    second_error,
                    finish_reason=getattr(second, "finish_reason", None),
                )
            ) from second_error
