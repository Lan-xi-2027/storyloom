"""Fetch short public web snippets for character nickname lookups."""

from __future__ import annotations

import html
import re

import httpx

SEARCH_TIMEOUT_SECONDS = 10.0
MAX_SNIPPET_CHARS = 240
MAX_SNIPPETS = 3

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
    ),
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
_SO_BLOCKS = re.compile(r'(?is)<li[^>]+class="res-list[^"]*".*?</li>')
_BING_BLOCKS = re.compile(r'(?is)<li class="b_algo".*?</li>')
_SCRIPT_STYLE = re.compile(r"(?is)<(script|style).*?</\1>")
_TAGS = re.compile(r"(?s)<[^>]+>")
_SPACES = re.compile(r"\s+")
_FEEDBACK = re.compile(r"\s*反馈\s*$")


def _clean(fragment: str) -> str:
    text = _SCRIPT_STYLE.sub(" ", fragment)
    text = _TAGS.sub(" ", text)
    text = html.unescape(text)
    return _SPACES.sub(" ", text).strip()


def extract_snippets(
    source: str, pattern: re.Pattern[str] = _SO_BLOCKS, limit: int = MAX_SNIPPETS
) -> list[str]:
    """Pull plain-text result snippets out of a search engine HTML page."""
    snippets: list[str] = []
    for block in pattern.findall(source):
        text = _FEEDBACK.sub("", _clean(block))
        if len(text) < 12:
            continue
        snippets.append(text[:MAX_SNIPPET_CHARS])
        if len(snippets) >= limit:
            break
    return snippets


async def search_nicknames(
    query: str,
    *,
    client: httpx.AsyncClient | None = None,
    timeout: float = SEARCH_TIMEOUT_SECONDS,
) -> list[str]:
    """Return up to three short snippets about a character's nickname/aliases.

    The primary source is the public 360 search results page; Bing is a fallback.
    Network failures are swallowed and yield an empty list so callers can continue.
    """
    query = query.strip()
    if not query:
        return []
    own_client = client is None
    http = client or httpx.AsyncClient(headers=_HEADERS, follow_redirects=True)
    try:
        try:
            response = await http.get("https://www.so.com/s", params={"q": query}, timeout=timeout)
            response.raise_for_status()
            snippets = extract_snippets(response.text, _SO_BLOCKS)
            if snippets:
                return snippets
        except httpx.HTTPError:
            pass
        try:
            response = await http.get(
                "https://www.bing.com/search",
                params={"q": query, "setlang": "zh-Hans", "cc": "CN"},
                timeout=timeout,
            )
            response.raise_for_status()
            return extract_snippets(response.text, _BING_BLOCKS)
        except httpx.HTTPError:
            return []
    finally:
        if own_client:
            await http.aclose()
