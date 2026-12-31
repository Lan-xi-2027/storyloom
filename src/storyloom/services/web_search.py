"""Fetch short public web snippets for character lookups and research."""

from __future__ import annotations

import asyncio
import html
import json
import re
from collections.abc import Sequence

import httpx

SEARCH_TIMEOUT_SECONDS = 10.0
SEARCH_RETRY_DELAY_SECONDS = 0.8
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
_BAIDU_HEADS = re.compile(r"(?is)<h3[^>]*>.*?</h3>")
_BAIDU_TEXT = re.compile(r'(?s)"text"\s*:\s*"((?:[^"\\]|\\.)*)"')
_BAIDU_NOISE = re.compile(r'[{}"\[\]:,]+')
_BAIDU_JUNK_TITLE = re.compile(r"百度图片|扫码下载|相关搜索|图片大全|百度一下")
_QUERY_TERM = re.compile(r"[\u4e00-\u9fff]{2,}|[A-Za-z0-9]{2,}")
# Intent words that almost every result for a costume/nickname query contains. A
# result must mention at least one non-generic term (normally the character name)
# to count as relevant; otherwise the query's generic words alone would let junk in.
_GENERIC_TERMS = frozenset(
    {
        "设定",
        "服装",
        "穿搭",
        "装扮",
        "服饰",
        "造型",
        "配色",
        "颜色",
        "配饰",
        "配件",
        "设计",
        "细节",
        "服设",
        "服装设计",
        "服装设定",
        "服装配色",
        "公式服",
        "立绘",
        "角色",
        "人物",
        "官方",
        "同人",
        "便服",
        "日常",
        "外观",
        "样式",
        "昵称",
        "网名",
        "别名",
        "称呼",
        "外号",
        "服装风格",
        "风格",
        "costume",
        "costumes",
        "outfit",
        "outfits",
        "clothing",
        "clothes",
        "design",
        "setting",
        "settings",
        "reference",
        "color",
        "colors",
        "colour",
        "colours",
        "accessory",
        "accessories",
        "details",
        "nickname",
        "nicknames",
        "alias",
        "aliases",
    }
)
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
    source: str,
    pattern: re.Pattern[str] = _SO_BLOCKS,
    limit: int = MAX_SNIPPETS,
    terms: Sequence[str] = (),
) -> list[str]:
    """Pull plain-text result snippets out of a search engine HTML page.

    When ``terms`` are given, only snippets that mention at least one query term
    are kept; this drops unrelated results (for example a search engine matching
    only the first character of a Chinese name).
    """
    snippets: list[str] = []
    for block in pattern.findall(source):
        text = _FEEDBACK.sub("", _clean(block))
        if len(text) < 12 or not _is_relevant(text, terms):
            continue
        snippets.append(text[:MAX_SNIPPET_CHARS])
        if len(snippets) >= limit:
            break
    return snippets


def query_terms(query: str) -> list[str]:
    """Return the meaningful match terms of a query, used for relevance checks.

    A CJK run with no spaces is split into overlapping bigrams and trigrams, so
    ``洛天依公式服设定`` still matches a snippet that mentions ``洛天依``. Short
    runs (two or three characters, such as most names) stay whole.
    """
    terms: list[str] = []
    for match in _QUERY_TERM.finditer(query):
        term = match.group(0).casefold()
        if re.search(r"[\u4e00-\u9fff]", term) and len(term) > 3:
            pieces = [
                term[index : index + size]
                for size in (3, 2)
                for index in range(len(term) - size + 1)
            ]
        else:
            pieces = [term]
        for piece in pieces:
            if piece and piece not in terms:
                terms.append(piece)
    return terms


def _is_relevant(text: str, terms: Sequence[str]) -> bool:
    if not terms:
        return True
    haystack = text.casefold()
    required = [term for term in terms if term not in _GENERIC_TERMS] or list(terms)
    return any(term in haystack for term in required)


def _baidu_body(region: str) -> str:
    """Pull the readable result text from a Baidu result region."""
    texts: list[str] = []
    for raw in _BAIDU_TEXT.findall(region)[:3]:
        try:
            value = json.loads('"' + raw + '"')
        except (ValueError, json.JSONDecodeError):
            value = raw
        value = _SPACES.sub(" ", str(value)).strip()
        if len(value) >= 8:
            texts.append(value)
    if texts:
        return " ".join(texts)
    plain = _clean(_SCRIPT_STYLE.sub(" ", region))
    return _SPACES.sub(" ", _BAIDU_NOISE.sub(" ", plain)).strip()


def extract_baidu_snippets(
    source: str, limit: int = MAX_SNIPPETS, terms: Sequence[str] = ()
) -> list[str]:
    """Pull plain-text snippets out of a Baidu results page."""
    heads = list(_BAIDU_HEADS.finditer(source))
    snippets: list[str] = []
    for index, head in enumerate(heads):
        title = _FEEDBACK.sub("", _clean(head.group(0)))
        if len(title) < 4 or _BAIDU_JUNK_TITLE.search(title):
            continue
        end = (
            heads[index + 1].start()
            if index + 1 < len(heads)
            else min(len(source), head.end() + 8000)
        )
        body = _baidu_body(source[head.end() : end])
        snippet = _SPACES.sub(" ", f"{title} {body}").strip()[:MAX_SNIPPET_CHARS]
        if len(snippet) < 12 or not _is_relevant(snippet, terms):
            continue
        snippets.append(snippet)
        if len(snippets) >= limit:
            break
    return snippets


async def search_nicknames(
    query: str,
    *,
    client: httpx.AsyncClient | None = None,
    timeout: float = SEARCH_TIMEOUT_SECONDS,
    attempts: int = 1,
    retry_delay: float = SEARCH_RETRY_DELAY_SECONDS,
) -> list[str]:
    """Return up to three short snippets about a character's nickname/aliases.

    The primary source is the public 360 search results page; Bing and then Baidu
    are fallbacks. Results that do not mention any query term are discarded, so a
    search engine matching only one character of a name cannot inject noise.
    Network failures are swallowed and yield an empty list so callers can continue.
    ``attempts`` retries the primary source (after ``retry_delay`` seconds) before
    falling back; a burst of parallel requests is often answered with an anti-bot
    page that has no result blocks.
    """
    query = query.strip()
    if not query:
        return []
    terms = query_terms(query)
    own_client = client is None
    http = client or httpx.AsyncClient(headers=_HEADERS, follow_redirects=True)
    try:
        for attempt in range(max(1, int(attempts))):
            if attempt:
                await asyncio.sleep(max(0.0, retry_delay))
            try:
                response = await http.get(
                    "https://www.so.com/s", params={"q": query}, timeout=timeout
                )
                response.raise_for_status()
                snippets = extract_snippets(response.text, _SO_BLOCKS, terms=terms)
                if snippets:
                    return snippets
            except httpx.HTTPError:
                continue
        try:
            response = await http.get(
                "https://www.bing.com/search",
                params={"q": query, "setlang": "zh-Hans", "cc": "CN"},
                timeout=timeout,
            )
            response.raise_for_status()
            snippets = extract_snippets(response.text, _BING_BLOCKS, terms=terms)
            if snippets:
                return snippets
        except httpx.HTTPError:
            pass
        try:
            response = await http.get(
                "https://www.baidu.com/s", params={"wd": query}, timeout=timeout
            )
            response.raise_for_status()
            return extract_baidu_snippets(response.text, terms=terms)
        except httpx.HTTPError:
            return []
    finally:
        if own_client:
            await http.aclose()


# The same public search page is reused for other short lookups (for example costume
# research); the original name stays for backward compatibility.
search_web = search_nicknames
