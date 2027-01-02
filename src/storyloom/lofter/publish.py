"""Option validation for publishing a StoryLoom article to LOFTER.

Only the web "text" composer (``https://www.lofter.com/#publish=text``) is
implemented.  Long-form articles and long-series chapters use different
editors whose publish flow could not be verified without a real login, so they
are rejected with an explicit explanation instead of half-working.
"""

# 中文提示信息使用全角标点, 与项目其它中文模块一致.
# ruff: noqa: RUF001

from __future__ import annotations

from typing import Any

from storyloom.lofter.convert import (
    MAX_TEXT_TITLE,
    clip_title,
    parse_tags,
    storyloom_to_lofter_html,
    validate_tags,
)
from storyloom.services.richtext import text_stats

PUBLISH_MODES = ("assist", "auto", "draft")
PUBLISH_KINDS = ("text",)
ALLOWED_PUBLISH_OPTIONS = frozenset(
    {
        "title",
        "tags",
        "mode",
        "kind",
        "chapter_id",
        "collection_id",
        "allow_image_placeholders",
    }
)
DEFAULT_TITLE = "无标题"
MIN_TEXT_WORDS_WARNING = 1500


def _as_chapter_id(value: Any) -> int | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("chapter_id 必须是整数。")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("chapter_id 必须是整数。") from exc


def prepare_publish(
    options: dict[str, Any] | None, article: dict[str, Any] | None
) -> dict[str, Any]:
    """Validate publish options against an article row and build the payload.

    Returns a normalized dictionary with ``title``, ``tags``, ``mode``,
    ``content``, ``html`` and derived warning flags.  Raises ``ValueError``
    with a readable message for every invalid or unsupported combination.
    """
    if not isinstance(article, dict) or not article:
        raise ValueError("找不到要发布的文章，请刷新文章列表后重试。")
    if options is None:
        options = {}
    if not isinstance(options, dict):
        raise ValueError("发布选项必须是一个字典。")
    unknown = sorted(set(options) - ALLOWED_PUBLISH_OPTIONS)
    if unknown:
        raise ValueError(f"未知的发布选项：{', '.join(unknown)}")

    mode = str(options.get("mode") or "assist").strip().lower()
    if mode not in PUBLISH_MODES:
        raise ValueError(f"不支持的发布模式：{mode}。可选：{' / '.join(PUBLISH_MODES)}。")

    kind = str(options.get("kind") or "text").strip().lower()
    if kind not in PUBLISH_KINDS:
        raise ValueError(
            "当前版本只支持老福特网页「文字」发文弹窗（#publish=text）。"
            "「长文章」编辑页与长篇连载合集章节的发布流程尚未在真实登录态下验证，"
            "因此没有实现；请改用「文字」发布，或在老福特的「长文章」编辑器里手动发布。"
        )

    collection_id = options.get("collection_id")
    if collection_id not in (None, "", 0, "0"):
        raise ValueError(
            "当前版本不支持直接发布到长篇连载合集（collection_id）。"
            "请先按「文字」发布，或在老福特的合集管理页手动添加章节。"
        )

    chapters = article.get("chapters") or []
    chapter_id = _as_chapter_id(options.get("chapter_id"))
    chapter: dict[str, Any] | None = None
    if chapter_id is not None:
        chapter = next(
            (item for item in chapters if str(item.get("id")) == str(chapter_id)),
            None,
        )
        if chapter is None:
            raise ValueError("所选章节不存在，可能已被删除，请重新选择。")

    if chapter is not None:
        content = str(chapter.get("content") or "")
        default_title = str(chapter.get("title") or article.get("title") or "")
    else:
        content = str(article.get("content") or "")
        default_title = str(article.get("title") or "")
    if not content.strip():
        hint = "所选章节" if chapter is not None else "这篇文章"
        raise ValueError(f"{hint}的正文为空，没有可发布的内容。")

    raw_title = options.get("title")
    if raw_title is None:
        raw_title = default_title
    if not isinstance(raw_title, str):
        raise ValueError("标题必须是文本。")
    title, truncated = clip_title(raw_title, MAX_TEXT_TITLE)
    if not title:
        title = DEFAULT_TITLE
    # LOFTER accepts untitled text posts; an empty custom title is represented
    # with a readable placeholder so the browser verification step can match it.

    tags = parse_tags(options.get("tags"))
    validate_tags(tags)

    stats = text_stats(content)
    images = int(stats.get("images") or 0)
    allow_placeholders = bool(options.get("allow_image_placeholders", False))
    if images and mode in ("auto", "draft") and not allow_placeholders:
        raise ValueError(
            f"正文包含 {images} 张图片；当前版本不会自动上传图片到老福特图床。"
            "自动发布/存为草稿会把图片替换成占位文字，因此已阻止本次操作。"
            "请改用「仅预填」模式并在浏览器编辑器中手动插入图片，"
            "或在选项中设置 allow_image_placeholders=True 明确接受占位符。"
        )

    html = storyloom_to_lofter_html(content)
    if not html:
        raise ValueError("正文渲染后为空，请检查文章内容。")

    warnings: list[str] = []
    if truncated:
        warnings.append(f"标题超过老福特文字弹窗的 {MAX_TEXT_TITLE} 字上限，已截断为：{title}")
    if images:
        warnings.append(
            f"正文包含 {images} 张图片，未上传到老福特；正文中以 [图片] 占位，"
            "请在浏览器编辑器中手动替换为真实图片。"
        )
    if kind == "text" and stats.get("words", 0) < MIN_TEXT_WORDS_WARNING:
        warnings.append(
            f"正文约 {stats.get('words', 0)} 字，少于 1500 字。"
            "社区反馈文字弹窗发布少于 1500 字可能报 VALIDATION_FAILED（存草稿不受限）；"
            "若发布被拒绝，请改用草稿或长文章。"
        )

    return {
        "article_id": article.get("id"),
        "title": title,
        "title_truncated": truncated,
        "tags": tags,
        "mode": mode,
        "kind": kind,
        "chapter_id": chapter_id,
        "content": content,
        "html": html,
        "images": images,
        "allow_image_placeholders": allow_placeholders,
        "word_count": int(stats.get("words") or 0),
        "warnings": warnings,
    }
