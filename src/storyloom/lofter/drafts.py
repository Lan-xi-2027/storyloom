"""Heuristics that turn unknown LOFTER JSON payloads and DOM rows into drafts.

LOFTER has no public draft API.  The browser backend therefore records JSON
responses and DOM rows while the user's own logged-in browser session visits
the draft box, and these pure helpers guess which objects are drafts and where
their content lives.  Keeping them free of Playwright makes them easy to test
with real-world payload shapes.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urljoin

from storyloom.lofter.convert import looks_like_html

# Title keys that clearly name a post/draft.  A bare ``name`` is deliberately
# excluded: tag and user records also use it.
_TITLE_KEYS = (
    "title",
    "postTitle",
    "draftTitle",
    "articleTitle",
    "contentTitle",
    "textTitle",
    "displayTitle",
)
_ID_KEYS = ("draftId", "draftID", "postId", "postID", "articleId", "itemId", "id")
_EXCLUDED_ID_KEYS = frozenset(
    {
        "blogid",
        "userid",
        "collectionid",
        "ownerid",
        "authorid",
        "parentid",
        "tagid",
        "categoryid",
        "typeid",
        "status",
        "uid",
        "targetblogid",
        "grainid",
        "grainuserid",
        "replyid",
        "commentid",
        "topicid",
        "themeid",
        "roleid",
    }
)
_TIME_KEYS = (
    "updatedAt",
    "updateTime",
    "updated_at",
    "modifyTime",
    "modifiedAt",
    "modified_at",
    "gmtModified",
    "lastModified",
    "lastEditTime",
    "editTime",
    "createTime",
    "createdAt",
    "publishTime",
    "showTime",
)
_CONTENT_FIELDS = (
    "content",
    "contentHtml",
    "contentHTML",
    "content_html",
    "html",
    "body",
    "contentText",
    "textContent",
    "draftContent",
    "text",
)
_DIGEST_FIELDS = ("digest", "summary", "excerpt", "description", "abstract")
_FULL_CONTENT_FIELDS = frozenset(
    {
        "content",
        "contenthtml",
        "content_html",
        "html",
        "body",
        "contenttext",
        "textcontent",
        "draftcontent",
    }
)
_DIGEST_FIELDS_LOWER = frozenset(field.lower() for field in _DIGEST_FIELDS)
_WORD_COUNT_KEYS = (
    "wordCount",
    "word_count",
    "wordNum",
    "words",
    "charCount",
    "char_count",
    "textLength",
    "contentLength",
    "length",
)
_URL_KEYS = (
    "url",
    "link",
    "editUrl",
    "editLink",
    "draftUrl",
    "draftLink",
    "postUrl",
    "href",
    "shareUrl",
)
_ID_STRING_RE = re.compile(r"^[A-Za-z0-9_\-:.]{1,64}$")
_TIME_RE = re.compile(
    r"(\d{4})[-/年.](\d{1,2})[-/月.](\d{1,2})日?(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?"
)
_DATE_SEARCH_RE = re.compile(
    r"\d{4}[-/年.]\d{1,2}[-/月.]\d{1,2}日?(?:\s*\d{1,2}:\d{2}(?::\d{2})?)?"
)
_RELATIVE_TIME_RE = re.compile(r"(刚刚|\d+\s*(?:秒|分钟|小时|天|周|个月|月|年)前|今天|昨天|前天)")
_WORD_COUNT_SEARCH_RE = re.compile(r"(\d+)\s*字")
_ACTION_WORDS = frozenset(
    {
        "编辑",
        "删除",
        "发布",
        "查看",
        "复制",
        "草稿",
        "草稿箱",
        "更新",
        "继续编辑",
        "设置",
        "更多",
        "分享",
        "置顶",
        "存为草稿",
        "移到回收站",
        "彻底删除",
        "写文",
        "创作中心",
    }
)


# ---------------------------------------------------------------------------
# Small value helpers
# ---------------------------------------------------------------------------


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _fold(value: Any) -> str:
    return " ".join(str(value or "").split())


def _lowered(item: dict[str, Any]) -> dict[str, Any]:
    return {str(key).lower(): key for key in item}


def _is_id_value(value: Any) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int):
        return value > 0
    if isinstance(value, str):
        candidate = value.strip()
        if not candidate or candidate.lower() in {"0", "null", "none", "undefined"}:
            return False
        return bool(_ID_STRING_RE.match(candidate))
    return False


def _item_id(item: dict[str, Any]) -> str:
    key = _id_key(item)
    return str(item[key]).strip() if key else ""


def _id_key(item: dict[str, Any]) -> str | None:
    lowered = _lowered(item)
    for key in _ID_KEYS:
        actual = lowered.get(key.lower())
        if actual is not None and _is_id_value(item[actual]):
            return actual
    for low, actual in lowered.items():
        if not low.endswith("id") or low in _EXCLUDED_ID_KEYS:
            continue
        if _is_id_value(item[actual]):
            return actual
    return None


def _title_key(item: dict[str, Any]) -> str | None:
    lowered = _lowered(item)
    for key in _TITLE_KEYS:
        actual = lowered.get(key.lower())
        if actual is not None and isinstance(item[actual], str):
            return actual
    for low, actual in lowered.items():
        if low.endswith("title") and isinstance(item[actual], str):
            return actual
    return None


def _first_present(item: dict[str, Any], names: tuple[str, ...]) -> Any:
    lowered = _lowered(item)
    for name in names:
        actual = lowered.get(name.lower())
        if actual is not None and item[actual] not in (None, ""):
            return item[actual]
    return None


def normalize_timestamp(value: Any) -> str:
    """Best-effort normalisation of epoch/ISO/Chinese date values for display."""
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (int, float)):
        return _from_epoch(float(value))
    text = str(value).strip()
    if not text:
        return ""
    if re.fullmatch(r"\d{10,13}", text):
        return _from_epoch(float(text))
    candidate = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        parsed = None
    if parsed is not None:
        try:
            return parsed.isoformat(timespec="seconds")
        except ValueError:  # pragma: no cover - extreme years
            return text[:40]
    match = _TIME_RE.search(text)
    if match:
        year, month, day, hour, minute, second = match.groups()
        date = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
        if hour is not None:
            date += f" {int(hour):02d}:{minute}:{second or '00'}"
        return date
    relative = _RELATIVE_TIME_RE.search(text)
    if relative:
        return relative.group(1).replace(" ", "")
    return text[:40]


def _from_epoch(value: float) -> str:
    if value <= 0:
        return ""
    if value >= 1e11:  # milliseconds
        value /= 1000.0
    if not (9e8 <= value <= 4e9):
        return ""
    try:
        return datetime.fromtimestamp(value, tz=UTC).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return ""


def _absolute_url(value: Any) -> str:
    text = _as_text(value).strip()
    if not text:
        return ""
    if text.startswith("//"):
        return "https:" + text
    if text.startswith(("http://", "https://")):
        return text
    if text.startswith("/"):
        return "https://www.lofter.com" + text
    if text.startswith("#"):
        return ""
    return urljoin("https://www.lofter.com/", text)


def _infer_url(item: dict[str, Any]) -> str:
    lowered = _lowered(item)
    for key in _URL_KEYS:
        actual = lowered.get(key.lower())
        if actual is None:
            continue
        candidate = _absolute_url(item[actual])
        if candidate:
            return candidate
    permalink = _first_present(item, ("permalink", "postPermalink"))
    if isinstance(permalink, str) and permalink.strip():
        blog_name = _as_text(item.get("blogName") or item.get("blog_name")).strip()
        if blog_name:
            return f"https://{blog_name}.lofter.com/post/{permalink.strip()}"
        return f"https://www.lofter.com/front/post/{permalink.strip()}"
    return ""


def _infer_kind(item: dict[str, Any], url_hint: str) -> str:
    lowered = _lowered(item)
    explicit = _first_present(item, ("kind", "typeName", "postTypeName", "draftTypeName"))
    if isinstance(explicit, str) and explicit.strip():
        text = explicit.strip().lower()
        if any(word in text for word in ("long", "series", "长", "连载", "合集")):
            return "long"
        if any(word in text for word in ("image", "photo", "pic", "图")):
            return "image"
        if any(word in text for word in ("text", "word", "文字", "文章")):
            return "text"
        if any(word in text for word in ("video", "视频")):
            return "video"
        return text[:20]
    for key in ("type", "postType", "draftType"):
        actual = lowered.get(key)
        if actual is not None and item[actual] not in (None, ""):
            value = item[actual]
            if isinstance(value, int) and not isinstance(value, bool):
                return f"type:{value}"
            if isinstance(value, str) and value.strip() and not value.strip().isdigit():
                return value.strip().lower()[:20]
    long_hint = f"{url_hint} {' '.join(str(key) for key in lowered)}".lower()
    if any(
        word in long_hint for word in ("collectionid", "longseries", "long-series", "long_series")
    ):
        return "long"
    if any("image" in key for key in lowered):
        return "image"
    return "draft"


def _infer_word_count(item: dict[str, Any]) -> int | None:
    lowered = _lowered(item)
    for key in _WORD_COUNT_KEYS:
        actual = lowered.get(key.lower())
        if actual is None:
            continue
        value = item[actual]
        if isinstance(value, bool):
            continue
        if isinstance(value, int) and 0 <= value < 10**9:
            return value
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
    return None


# ---------------------------------------------------------------------------
# Network JSON payloads -> draft rows
# ---------------------------------------------------------------------------


def _walk(node: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[Any, tuple[str, ...]]]:
    yield node, path
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _walk(value, (*path, str(key)))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _walk(value, (*path, str(index)))


def _content_present(item: dict[str, Any]) -> bool:
    lowered = _lowered(item)
    for field in _CONTENT_FIELDS:
        actual = lowered.get(field.lower())
        if actual is not None and isinstance(item[actual], str) and item[actual].strip():
            return True
    return False


def _score_item(
    item: dict[str, Any], url_hint: str, path: tuple[str, ...]
) -> tuple[int, list[str]]:
    lowered = _lowered(item)
    score = 0
    reasons: list[str] = []
    hint = f"{url_hint} {' '.join(path)}".lower()
    if "draft" in hint or "草稿" in hint:
        score += 4
        reasons.append("draft-hint")
    if any("draft" in key for key in lowered):
        score += 3
        reasons.append("draft-key")
    if "draft" in lowered:
        value = item[lowered["draft"]]
        if isinstance(value, bool):
            score += 3 if value else -2
            reasons.append("draft-flag")
        elif isinstance(value, dict):
            score += 2
            reasons.append("draft-object")
        elif str(value).lower() in {"1", "true", "yes", "draft"}:
            score += 3
            reasons.append("draft-value")
    if "isdraft" in lowered and item[lowered["isdraft"]] in (True, 1, "1", "true", "True"):
        score += 3
        reasons.append("is-draft")
    for key in ("status", "draftstatus", "state"):
        actual = lowered.get(key)
        if actual is not None:
            value = str(item[actual]).lower()
            if "draft" in value or "草稿" in value or value == "unpublished":
                score += 2
                reasons.append("draft-status")
    content_present = _content_present(item)
    if content_present:
        score += 2
        reasons.append("content")
    if any(key.lower() in lowered for key in _TIME_KEYS):
        score += 1
        reasons.append("time")
    if any(key.lower() in lowered for key in ("tag", "tags", "tagList", "tagListName")):
        score += 1
        reasons.append("tags")
    if any(lowered.get(key) not in (None, "") for key in ("permalink", "publishtime")):
        score -= 3
        reasons.append("published-hint")
    if (
        any(key in lowered for key in ("blognickname", "nickname", "bigavaimg", "avatar"))
        and not content_present
    ):
        score -= 2
        reasons.append("account-hint")
    return score, reasons


def _normalize_network_item(
    item: dict[str, Any],
    title_key: str,
    id_key: str,
    url_hint: str,
    path: tuple[str, ...],
    score: int,
) -> dict[str, Any]:
    remote_id = str(item[id_key]).strip()
    title = _fold(item.get(title_key, ""))
    updated_raw = _first_present(item, _TIME_KEYS)
    draft: dict[str, Any] = {
        "id": remote_id,
        "title": title,
        "updated_at": normalize_timestamp(updated_raw),
        "kind": _infer_kind(item, url_hint),
        "url": _infer_url(item),
        "word_count": _infer_word_count(item),
        "source": "network",
        "_score": score,
        "_path": ".".join(path[-4:]),
    }
    for key in _CONTENT_FIELDS + _DIGEST_FIELDS:
        actual = _lowered(item).get(key.lower())
        if actual is not None and isinstance(item[actual], str) and item[actual].strip():
            draft["_content_fields"] = sorted(
                {
                    *draft.get("_content_fields", []),
                    key,
                }
            )
    return draft


def drafts_from_payloads(payloads: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract draft rows from captured JSON responses.

    ``payloads`` items are ``{"url": str, "json": Any}``.  An object is
    accepted when it has a title-ish and id-ish scalar and enough evidence
    that it is a draft (URL/path/keys say "draft", a draft flag/status, or
    content fields on a draft endpoint).  Published-post shapes carrying
    ``permalink``/``publishTime`` without draft evidence are rejected.
    """
    found: list[dict[str, Any]] = []
    for payload in payloads or []:
        if not isinstance(payload, dict):
            continue
        url_hint = str(payload.get("url") or "")
        data = payload.get("json")
        if data is None:
            continue
        for node, path in _walk(data):
            if not isinstance(node, dict):
                continue
            title_key = _title_key(node)
            id_key = _id_key(node)
            if title_key is None or id_key is None:
                continue
            score, _reasons = _score_item(node, url_hint, path)
            title = _fold(node.get(title_key, ""))
            explicit = (
                "draft" in f"{url_hint} {' '.join(path)}".lower()
                or "草稿" in f"{url_hint} {' '.join(path)}"
                or any("draft" in str(key).lower() for key in node)
                or "isdraft" in _lowered(node)
            )
            if score < 3:
                continue
            if not title and not explicit:
                continue
            found.append(_normalize_network_item(node, title_key, id_key, url_hint, path, score))
    deduped: dict[str, dict[str, Any]] = {}
    for draft in found:
        remote_id = draft["id"]
        current = deduped.get(remote_id)
        if current is None or _richness(draft) > _richness(current):
            deduped[remote_id] = draft
    return list(deduped.values())


# ---------------------------------------------------------------------------
# DOM rows -> draft rows
# ---------------------------------------------------------------------------


def _date_from_text(text: str) -> str:
    match = _DATE_SEARCH_RE.search(text)
    if match:
        return normalize_timestamp(match.group(0))
    relative = _RELATIVE_TIME_RE.search(text)
    return relative.group(1).replace(" ", "") if relative else ""


def _id_from_href(href: str) -> str:
    patterns = (
        r"/drafts?/(\d+)",
        r"[?&](?:id|draftId|draft_id)=(\d+)",
        r"/(?:post|edit|long)/(\d+)",
        r"/(\d{4,})(?:[/?#]|$)",
    )
    for pattern in patterns:
        match = re.search(pattern, href, flags=re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


def drafts_from_dom_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Turn generic DOM row dictionaries (from ``DRAFTS_DOM_JS``) into drafts."""
    drafts: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        links = [link for link in (row.get("links") or []) if isinstance(link, dict)]
        title = ""
        href = ""
        for link in links:
            link_title = _fold(link.get("text"))
            link_href = str(link.get("href") or "").strip()
            if not link_title or len(link_title) > 80:
                continue
            if link_title in _ACTION_WORDS or _ACTION_WORDS.issuperset({link_title}):
                continue
            if re.fullmatch(r"[\d\s\-:/.月日年]+", link_title):
                continue
            title = link_title
            href = link_href
            break
        if not title:
            first_line = next((line.strip() for line in text.splitlines() if line.strip()), "")
            stripped = _DATE_SEARCH_RE.sub(" ", first_line)
            stripped = _RELATIVE_TIME_RE.sub(" ", stripped)
            stripped = _WORD_COUNT_SEARCH_RE.sub(" ", stripped)
            title = re.sub(r"\s+", " ", stripped).strip()
            title = re.sub(r"(?:\s*[·•|]\s*){2,}", " ", title)
            title = re.sub(r"\s+", " ", title).strip(" ·•|-—/")
        if not title or len(title) > 100:
            continue
        if not href:
            href = str(row.get("href") or "").strip()
        href_abs = _absolute_url(href) if href else ""
        date_text = normalize_timestamp(row.get("time")) or _date_from_text(text)
        word_match = _WORD_COUNT_SEARCH_RE.search(text)
        hay = f"{href_abs} {text}".lower()
        looks_draft = bool(re.search(r"draft|草稿", hay))
        looks_like_entry = bool(
            re.search(r"/edit|/post/|/blog/|/draft|/manage|/long", href_abs, re.I)
        )
        if not (looks_draft or looks_like_entry or date_text or word_match):
            continue
        remote_id = _id_from_href(href_abs)
        if not remote_id:
            digest = hashlib.sha1(f"{href_abs}|{title}".encode()).hexdigest()[:12]
            remote_id = f"dom:{digest}"
        if remote_id in seen:
            continue
        seen.add(remote_id)
        draft: dict[str, Any] = {
            "id": remote_id,
            "title": title,
            "updated_at": date_text,
            "kind": "long"
            if re.search(r"/long|long-series|连载", hay)
            else ("image" if "图片" in text and "文字" not in text else "draft"),
            "url": href_abs,
            "word_count": int(word_match.group(1)) if word_match else None,
            "source": "dom",
            "_score": 2,
        }
        drafts.append(draft)
    return drafts


def _richness(draft: dict[str, Any]) -> tuple[int, int, int]:
    score = int(draft.get("_score") or 0)
    filled = sum(
        1
        for key in ("title", "updated_at", "url", "word_count")
        if draft.get(key) not in (None, "", 0)
    )
    source = 1 if draft.get("source") == "network" else 0
    return (score, filled, source)


def merge_drafts(*groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge draft groups by id, preferring the richer/network record."""
    merged: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for group in groups:
        for draft in group or []:
            remote_id = str(draft.get("id") or "").strip()
            if not remote_id:
                continue
            current = merged.get(remote_id)
            if current is None:
                merged[remote_id] = dict(draft)
                order.append(remote_id)
                continue
            if _richness(draft) > _richness(current):
                base, other = dict(draft), current
            else:
                base, other = current, draft
            for key in ("title", "updated_at", "url", "word_count"):
                if not base.get(key) and other.get(key):
                    base[key] = other[key]
            if base.get("kind") in ("", "draft", None) and other.get("kind") not in (
                "",
                "draft",
                None,
            ):
                base["kind"] = other["kind"]
            sources = {base.get("source"), other.get("source")}
            if sources == {"network", "dom"}:
                base["source"] = "network+dom"
            merged[remote_id] = base
    result: list[dict[str, Any]] = []
    for remote_id in order:
        draft = {key: value for key, value in merged[remote_id].items() if not key.startswith("_")}
        draft["word_count"] = draft.get("word_count")
        draft["kind"] = draft.get("kind") or "draft"
        result.append(draft)
    return result


# ---------------------------------------------------------------------------
# Locating content inside payloads or editor DOM
# ---------------------------------------------------------------------------


def _strip_tags(value: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", value)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _score_content(value: str, field: str, source_url: str) -> dict[str, Any] | None:
    plain = _strip_tags(value)
    if not plain:
        return None
    lowered = field.lower()
    rank = min(len(plain), 50000) / 10.0
    if lowered in _FULL_CONTENT_FIELDS:
        rank += 5000.0
    elif lowered == "text":
        rank += 2000.0
    elif lowered in _DIGEST_FIELDS_LOWER:
        rank -= 3000.0
    if looks_like_html(value):
        rank += 300.0
    return {
        "content": value,
        "field": field,
        "source": "network",
        "source_url": source_url,
        "digest_only": lowered in _DIGEST_FIELDS_LOWER,
        "html": looks_like_html(value),
        "_rank": rank,
    }


def _best_content_in_node(node: Any, source_url: str) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for sub, _path in _walk(node):
        if not isinstance(sub, dict):
            continue
        lowered = _lowered(sub)
        for field in _CONTENT_FIELDS + _DIGEST_FIELDS:
            actual = lowered.get(field.lower())
            if actual is None:
                continue
            value = sub[actual]
            if not isinstance(value, str) or not value.strip():
                continue
            candidate = _score_content(value, field, source_url)
            if candidate is None:
                continue
            if best is None or candidate["_rank"] > best["_rank"]:
                best = candidate
    return best


def find_content_in_payloads(
    payloads: list[dict[str, Any]], target_id: str | None = None
) -> dict[str, Any] | None:
    """Find the best content string for ``target_id`` (or the whole payloads).

    Returns ``{content, field, source, source_url, digest_only, html}`` or
    ``None``.  When ``target_id`` is given, only dictionaries that carry that
    id (or sit under a key equal to it) are inspected.
    """
    target = str(target_id).strip() if target_id is not None else ""
    best: dict[str, Any] | None = None
    for payload in payloads or []:
        if not isinstance(payload, dict):
            continue
        source_url = str(payload.get("url") or "")
        data = payload.get("json")
        if data is None:
            continue
        for node, path in _walk(data):
            if not isinstance(node, dict):
                continue
            if target:
                node_id = _item_id(node)
                matched = node_id == target
                if not matched and path and path[-1] == target:
                    matched = True
                if not matched:
                    continue
            candidate = _best_content_in_node(node, source_url)
            if candidate is None:
                continue
            if best is None or candidate["_rank"] > best["_rank"]:
                best = candidate
    if best is not None:
        best = {key: value for key, value in best.items() if not key.startswith("_")}
    return best


def parse_page_state(html: str) -> list[dict[str, Any]]:
    """Extract JSON state blobs embedded as ``window.__initialize_data__ = {...}``."""
    payloads: list[dict[str, Any]] = []
    if not html:
        return payloads
    decoder = json.JSONDecoder()
    markers = ("window.__initialize_data__", "window.__INITIAL_STATE__", "window.__INITIAL_DATA__")
    for marker in markers:
        position = 0
        while True:
            index = html.find(marker, position)
            if index < 0:
                break
            position = index + len(marker)
            equals = html.find("=", position)
            if equals < 0 or equals - position > 80:
                continue
            brace = html.find("{", equals)
            if brace < 0:
                continue
            try:
                obj, _end = decoder.raw_decode(html, brace)
            except ValueError:
                continue
            payloads.append({"url": f"page:{marker}|{index}", "json": obj})
    return payloads


def pick_best_editor_candidate(candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Choose the editor/body-like DOM candidate with the most meaningful text."""
    best: dict[str, Any] | None = None
    best_rank = float("-inf")
    for candidate in candidates or []:
        if not isinstance(candidate, dict):
            continue
        html = candidate.get("html")
        if not isinstance(html, str) or not html.strip():
            continue
        plain = _strip_tags(html)
        if not plain and "<img" not in html.lower():
            continue
        weight = candidate.get("weight")
        if not isinstance(weight, (int, float)):
            weight = 0
        rank = float(weight) + min(len(plain), 60000) + (200.0 if looks_like_html(html) else 0.0)
        if rank > best_rank:
            best_rank = rank
            best = {
                "html": html,
                "source": str(candidate.get("source") or "dom"),
                "plain_length": len(plain),
            }
    return best


# ---------------------------------------------------------------------------
# JavaScript snippets (kept here so the browser layer stays small)
# ---------------------------------------------------------------------------

# Collect list-row shaped elements from whatever the draft page currently shows.
DRAFTS_DOM_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const rows = [];
  const seen = new Set();
  const nodes = document.querySelectorAll(
    'li, tr, [class*="draft" i], [class*="item" i], [class*="card" i]'
  );
  for (const el of nodes) {
    const text = ((el.innerText || el.textContent) || '').trim();
    if (text.length < 2 || text.length > 500) continue;
    if (/^draft(s)?$/i.test(String(el.className || ''))) continue;
    if (el.querySelector('li, tr')) continue;
    const links = Array.from(el.querySelectorAll('a[href]')).slice(0, 8).map((a) => ({
      href: a.href || '',
      text: clean(a.innerText || a.textContent),
    }));
    if (links.length > 6) continue;
    const timeEl = el.querySelector('time, [class*="time" i], [class*="date" i]');
    const time = timeEl
      ? clean(timeEl.innerText || timeEl.textContent || timeEl.getAttribute('datetime') || '')
      : '';
    const key = text + '|' + links.map((l) => l.href).join(',');
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({
      text: text.slice(0, 500),
      href: (links[0] && links[0].href) || '',
      links,
      time,
      tag: el.tagName,
      cls: String(el.className || '').slice(0, 80),
    });
    if (rows.length >= 200) break;
  }
  return rows;
}
"""

# Collect candidate editor bodies from the top document.
EDITOR_CANDIDATES_JS = r"""
() => {
  const out = [];
  const consider = (el, source, weight) => {
    if (!el) return;
    const html = el.tagName === 'TEXTAREA' ? (el.value || '') : (el.innerHTML || '');
    if (!html || !html.trim()) return;
    out.push({
      html, source, weight, tag: el.tagName,
      cls: String(el.className || '').slice(0, 80),
    });
  };
  document.querySelectorAll('[contenteditable="true"], [contenteditable=""]').forEach((el) => {
    consider(el, 'contenteditable', 60000);
  });
  document.querySelectorAll('textarea').forEach((el) => {
    const value = el.value || '';
    if (value.trim().length >= 40) consider(el, 'textarea', 40000);
  });
  return out;
}
"""

# Editor-like iframes on the page (top document only; Playwright reads frames directly).
EDITOR_IFRAMES_JS = r"""
() => Array.from(document.querySelectorAll('iframe')).map((f, index) => {
  const rect = f.getBoundingClientRect();
  return {
    index,
    title: f.getAttribute('title') || '',
    src: f.getAttribute('src') || '',
    id: f.id || '',
    visible: !!(rect.width && rect.height),
    name: f.getAttribute('name') || '',
  };
})
"""

# Links/buttons on the current page relevant for reaching the draft box.
DRAFT_LINKS_JS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const out = [];
  const seen = new Set();
  const els = document.querySelectorAll('a[href], button, [role="button"]');
  for (const el of els) {
    const text = clean(el.innerText || el.textContent || '');
    const label = clean(el.getAttribute('aria-label') || el.getAttribute('title') || '');
    const hay = text + ' ' + label;
    if (!/(草稿箱|草稿|创作中心|写文|作品管理|内容管理)/.test(hay)) continue;
    if (text.length > 30 && !label) continue;
    const href = el.href || el.getAttribute('href') || '';
    const key = hay + '|' + href;
    if (seen.has(key)) continue;
    seen.add(key);
    const rect = el.getBoundingClientRect();
    out.push({
      tag: el.tagName,
      text: text.slice(0, 60),
      label: label.slice(0, 60),
      href: href,
      visible: !!(rect.width && rect.height) && getComputedStyle(el).visibility !== 'hidden',
    });
    if (out.length >= 80) break;
  }
  return out;
}
"""
