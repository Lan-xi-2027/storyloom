"""LOFTER integration tests that need neither Playwright nor the network."""

from __future__ import annotations

import json
import sqlite3
import threading

import pytest

from storyloom.config import StoryConfig
from storyloom.db import Database
from storyloom.lofter import service as service_module
from storyloom.lofter.convert import (
    clip_title,
    html_to_storyloom,
    parse_tags,
    storyloom_to_lofter_html,
    validate_tags,
)
from storyloom.lofter.drafts import (
    drafts_from_dom_rows,
    drafts_from_payloads,
    find_content_in_payloads,
    merge_drafts,
    normalize_timestamp,
    parse_page_state,
    pick_best_editor_candidate,
)
from storyloom.lofter.errors import LofterError, LofterNotLoggedInError, LofterUnavailableError
from storyloom.lofter.publish import prepare_publish
from storyloom.lofter.service import (
    LofterService,
    _browser_paths,
    _clean_account,
    _image_extension,
    _sanitize_for_diagnostics,
    detected_browsers,
)
from storyloom.services.articles import ArticleService

# ruff: noqa: RUF001


# ---------------------------------------------------------------------------
# HTML conversion
# ---------------------------------------------------------------------------


def test_html_to_storyloom_preserves_blocks_inline_markup_and_entities():
    html = (
        "<div class='post'><p>第一段 <b>加粗</b> 和 <i>斜体</i> 以及 <u>下划线</u></p>"
        "<p>第二行<br>换行后 &amp; 实体 &lt;tag&gt;</p></div>"
    )
    result = html_to_storyloom(html)
    assert result == (
        "第一段 <b>加粗</b> 和 <i>斜体</i> 以及 <u>下划线</u>\n\n第二行\n换行后 & 实体 <tag>"
    )


def test_html_to_storyloom_strong_em_ins_and_whitespace_trim():
    html = "<p>  <strong> 粗 </strong><em>斜</em><ins>线</ins> </p>"
    # Outer whitespace of the block is trimmed; the space inside <strong> is
    # moved outside the tag and kept between the runs.
    assert html_to_storyloom(html) == "<b>粗</b> <i>斜</i><u>线</u>"


def test_html_to_storyloom_strips_script_style_and_form_controls():
    html = (
        "<p>保留</p><script>alert('x')</script><style>.a{color:red}</style>"
        "<noscript>不要</noscript><button>发布</button><iframe src='x'></iframe>"
    )
    result = html_to_storyloom(html)
    assert result == "保留"
    assert "alert" not in result and "color:red" not in result and "发布" not in result


def test_html_to_storyloom_lists_tables_headings_and_nested_divs():
    html = (
        "<h2>标题</h2><div><p>甲</p><p>乙</p></div>"
        "<ul><li>一</li><li>二</li></ul>"
        "<table><tr><th>姓名</th><th>年龄</th></tr><tr><td>蓝晞</td><td>22</td></tr></table>"
        "<blockquote>引用<br><br>空行</blockquote>"
    )
    result = html_to_storyloom(html)
    assert "标题" in result
    assert "甲\n\n乙" in result
    assert "• 一\n\n• 二" in result
    assert "姓名 | 年龄" in result
    assert "蓝晞 | 22" in result
    assert "引用\n\n空行" in result


def test_html_to_storyloom_plain_text_is_returned_unchanged():
    plain = "  纯文本\n\n第二段  <3\n保留首尾空格?  "
    assert html_to_storyloom(plain) == plain.strip()
    assert html_to_storyloom("") == ""


def test_html_to_storyloom_images_use_data_src_and_resolver_fallback():
    html = (
        '<p><img data-original="https://img.example/a.png?x=1" alt="插 图"></p>'
        '<p><img src="https://img.example/b.jpg"></p>'
        '<p><img src="data:image/png;base64,AAAA"></p>'
        '<p><img src="/relative/c.webp" alt="[bad](alt)"></p>'
    )

    def resolver(src: str, alt: str) -> str:
        if "a.png" in src:
            return "images/lofter/abc123.png"
        if "b.jpg" in src:
            raise RuntimeError("download failed")
        return ""

    result = html_to_storyloom(html, resolve_image=resolver)
    assert "![插 图](images/lofter/abc123.png)" in result
    # Failed downloads keep the remote URL so the text is not silently lost.
    assert "![](https://img.example/b.jpg)" in result
    assert "data:image" not in result
    assert "https://www.lofter.com/relative/c.webp" not in result
    assert "![bad alt](" in result


def test_html_to_storyloom_max_images_limit():
    html = "<p>" + "".join(f'<img src="https://img.example/{i}.png">' for i in range(5)) + "</p>"
    result = html_to_storyloom(html, max_images=2)
    assert result.count("![") == 2


def test_html_to_storyloom_lazy_image_and_links_keep_text():
    html = (
        '<p><a href="https://example.com"><b>链接文字</b></a></p>'
        '<p><img data-src="https://img.example/lazy.png"></p>'
    )
    result = html_to_storyloom(html)
    assert "<b>链接文字</b>" in result
    assert "https://img.example/lazy.png" in result


def test_storyloom_to_lofter_html_escapes_and_translates_markup():
    content = (
        "第一段 <b>粗</b> <i>斜</i> <u>线</u> "
        '<span style="color:#d24747">红</span>\n\n<段&>\n![图](images/a.png)\n\n\n末尾'
    )
    html = storyloom_to_lofter_html(content)
    assert html == (
        "<p>第一段 <strong>粗</strong> <em>斜</em> <u>线</u> 红</p>\n"
        "<p>&lt;段&amp;&gt;</p>\n"
        "<p>[图片：图]</p>\n"
        "<p>末尾</p>"
    )
    assert storyloom_to_lofter_html("") == ""
    assert storyloom_to_lofter_html("  \n\n  ") == ""


def test_title_and_tag_helpers():
    assert clip_title("  你好\n世界  ", 50) == ("你好 世界", False)
    assert clip_title("字" * 60, 50) == ("字" * 50, True)
    assert parse_tags("同人, 原创，CP、同人 #lofter#\n  ") == ["同人", "原创", "CP", "lofter"]
    assert parse_tags(["a", "A", " b "]) == ["a", "b"]
    assert parse_tags(None) == []
    validate_tags(["a"] * 10)
    with pytest.raises(ValueError):
        validate_tags(["a"] * 11)
    with pytest.raises(ValueError):
        validate_tags(["x" * 21])


# ---------------------------------------------------------------------------
# Draft heuristics
# ---------------------------------------------------------------------------

DRAFT_PAYLOAD = {
    "url": "https://www.lofter.com/lpt/draft/list.do",
    "json": {
        "meta": {"status": 200},
        "response": {
            "drafts": [
                {
                    "draftId": 101,
                    "title": "第一章 起风",
                    "updateTime": 1767225600000,
                    "content": "<p>正文一</p>",
                    "wordCount": 12,
                    "type": 1,
                },
                {
                    "draftId": 102,
                    "title": "",
                    "modifyTime": "2026-01-02 10:00:00",
                    "draft": True,
                    "contentText": "无标题正文",
                },
            ]
        },
    },
}


def test_drafts_from_payloads_various_shapes():
    payloads = [
        DRAFT_PAYLOAD,
        {
            "url": "https://www.lofter.com/front/feed/list",
            "json": {
                "response": {
                    "posts": [
                        {"id": 5, "title": "已发布", "permalink": "abc", "publishTime": 1767225600},
                        {
                            "id": 6,
                            "title": "带标记的草稿",
                            "isDraft": True,
                            "updateTime": 1767225600,
                        },
                    ]
                }
            },
        },
        {
            "url": "https://www.lofter.com/lpt/article/list",
            "json": {
                "response": {
                    "list": [
                        {
                            "id": 9,
                            "title": "状态草稿",
                            "permalink": "",
                            "draftStatus": "draft",
                            "updatedAt": "2026-01-02T03:04:05Z",
                        }
                    ]
                }
            },
        },
    ]
    drafts = {item["id"]: item for item in merge_drafts(drafts_from_payloads(payloads))}
    assert set(drafts) == {"101", "102", "6", "9"}
    assert "5" not in drafts  # published posts are rejected
    first = drafts["101"]
    assert first["title"] == "第一章 起风"
    assert first["updated_at"] == "2026-01-01T00:00:00+00:00"
    assert first["word_count"] == 12
    assert first["kind"] == "type:1"
    assert first["source"] == "network"
    assert "url" in first and not first["url"]
    assert drafts["102"]["title"] == ""
    assert drafts["102"]["updated_at"] == "2026-01-02T10:00:00"
    assert drafts["9"]["updated_at"] == "2026-01-02T03:04:05+00:00"
    # Internal scoring fields never leak into list_drafts()' public rows.
    assert all(not key.startswith("_") for item in drafts.values() for key in item)


def test_drafts_from_payloads_nested_path_and_url_inference():
    payloads = [
        {
            "url": "https://www.lofter.com/lpt/draft/detail",
            "json": {
                "response": {
                    "draft": {
                        "id": 77,
                        "title": "嵌套草稿",
                        "editUrl": "/front/blog/edit/77",
                        "collectionId": 12,
                        "tagList": ["同人"],
                    }
                }
            },
        },
        {
            "url": "https://www.lofter.com/lpt/post/list",
            "json": {
                "response": {
                    "posts": [
                        {
                            "postId": 88,
                            "title": "已发布长文",
                            "permalink": "xyz",
                            "blogName": "xinrenhome",
                            "publishTime": 1767225600,
                        }
                    ]
                }
            },
        },
    ]
    drafts = drafts_from_payloads(payloads)
    assert [item["id"] for item in drafts] == ["77"]
    assert drafts[0]["url"] == "https://www.lofter.com/front/blog/edit/77"
    assert drafts[0]["kind"] == "long"


def test_drafts_from_dom_rows_and_dedupe():
    rows = [
        {
            "text": "第一章 起风\n更新于 2026-01-02 10:00\n1200字\n编辑 删除",
            "href": "https://www.lofter.com/blog/x/draft/101",
            "links": [
                {"href": "https://www.lofter.com/blog/x/draft/101", "text": "第一章 起风"},
                {"href": "", "text": "编辑"},
            ],
            "time": "2026-01-02 10:00",
        },
        {
            "text": "无标题草稿 · 昨天 · 20字",
            "href": "",
            "links": [],
            "time": "昨天",
        },
        {"text": "导航 首页", "href": "https://www.lofter.com/", "links": [], "time": ""},
    ]
    drafts = drafts_from_dom_rows(rows)
    assert len(drafts) == 2
    first = drafts[0]
    assert first["id"] == "101"
    assert first["title"] == "第一章 起风"
    assert first["word_count"] == 1200
    assert first["updated_at"] == "2026-01-02T10:00:00"
    assert first["url"].endswith("/blog/x/draft/101")
    assert first["kind"] == "draft"
    second = drafts[1]
    assert second["id"].startswith("dom:")
    assert second["title"] == "无标题草稿"
    assert second["word_count"] == 20
    assert second["updated_at"] == "昨天"
    # Stable fallback id: the same row yields the same id on a second listing.
    assert drafts_from_dom_rows(rows)[1]["id"] == second["id"]


def test_merge_prefers_network_and_fills_dom_fields():
    network = [
        {
            "id": "101",
            "title": "第一章",
            "updated_at": "2026-01-01T00:00:00+00:00",
            "kind": "draft",
            "url": "",
            "word_count": None,
            "source": "network",
            "_score": 11,
        }
    ]
    dom = [
        {
            "id": "101",
            "title": "第一章 起风",
            "updated_at": "2026-01-02 10:00",
            "kind": "long",
            "url": "https://www.lofter.com/blog/x/draft/101",
            "word_count": 1200,
            "source": "dom",
            "_score": 2,
        },
        {"id": "999", "title": "仅 DOM", "kind": "draft", "source": "dom"},
    ]
    merged = merge_drafts(network, dom)
    assert [item["id"] for item in merged] == ["101", "999"]
    first = merged[0]
    assert first["title"] == "第一章"  # network record wins on conflicts
    assert first["url"] == "https://www.lofter.com/blog/x/draft/101"  # empty filled from DOM
    assert first["word_count"] == 1200
    assert first["kind"] == "long"
    assert first["source"] == "network+dom"


def test_find_content_and_parse_page_state():
    content = find_content_in_payloads([DRAFT_PAYLOAD], "101")
    assert content is not None
    assert content["content"] == "<p>正文一</p>"
    assert content["field"] == "content"
    assert content["digest_only"] is False
    assert content["html"] is True
    second = find_content_in_payloads([DRAFT_PAYLOAD], "102")
    assert second is not None and second["content"] == "无标题正文"
    assert find_content_in_payloads([DRAFT_PAYLOAD], "999") is None

    state_html = (
        "<html><script>window.__initialize_data__ = "
        '{"draftData":{"draftId":101,"content":"<p>状态里的正文</p>"}, '
        '"other":1};</script></html>'
    )
    payloads = parse_page_state(state_html)
    assert payloads and payloads[0]["url"].startswith("page:window.__initialize_data__")
    found = find_content_in_payloads(payloads, "101")
    assert found is not None and found["content"] == "<p>状态里的正文</p>"
    assert parse_page_state("no state here") == []
    assert parse_page_state("<script>window.__initialize_data__ = not-json;</script>") == []


def test_find_content_prefers_full_field_over_digest():
    payload = {
        "url": "https://www.lofter.com/lpt/post/detail",
        "json": {
            "response": {
                "post": {
                    "id": 3,
                    "title": "标题",
                    "digest": "只有摘要",
                    "content": "<p>完整正文，比摘要长很多。</p>",
                }
            }
        },
    }
    best = find_content_in_payloads([payload], "3")
    assert best is not None and best["field"] == "content" and best["digest_only"] is False
    digest_only = {
        "url": "https://www.lofter.com/lpt/post/detail",
        "json": {"response": {"post": {"id": 4, "title": "标题", "digest": "只有摘要"}}},
    }
    best_digest = find_content_in_payloads([digest_only], "4")
    assert best_digest is not None and best_digest["digest_only"] is True
    assert best_digest["content"] == "只有摘要"


def test_pick_best_editor_candidate_prefers_editor_iframe_weight():
    candidates = [
        {"html": "<p>普通区域里较短的一段</p>", "source": "contenteditable", "weight": 1000},
        {"html": "<p>编辑器里的完整正文</p>", "source": "contenteditable", "weight": 80000},
        {"html": "   ", "source": "textarea", "weight": 90000},
    ]
    best = pick_best_editor_candidate(candidates)
    assert best is not None
    assert best["html"] == "<p>编辑器里的完整正文</p>"
    assert best["source"] == "contenteditable"
    assert pick_best_editor_candidate([]) is None


def test_normalize_timestamp_variants():
    assert normalize_timestamp(1767225600) == "2026-01-01T00:00:00+00:00"
    assert normalize_timestamp(1767225600000) == "2026-01-01T00:00:00+00:00"
    assert normalize_timestamp("1767225600") == "2026-01-01T00:00:00+00:00"
    assert normalize_timestamp("2026-01-02T03:04:05Z") == "2026-01-02T03:04:05+00:00"
    assert normalize_timestamp("2026-01-02 10:00:00") == "2026-01-02T10:00:00"
    assert normalize_timestamp("2026年1月2日 10:05") == "2026-01-02 10:05:00"
    assert normalize_timestamp("3天前") == "3天前"
    assert normalize_timestamp(None) == ""
    assert normalize_timestamp(True) == ""
    assert normalize_timestamp(0) == ""


# ---------------------------------------------------------------------------
# Publish option validation
# ---------------------------------------------------------------------------


def _article() -> dict:
    return {
        "id": 3,
        "title": "测试文章",
        "content": "第一段 <b>粗</b>\n\n第二段",
        "chapters": [
            {"id": 11, "title": "章节一", "content": "章节正文"},
            {"id": 12, "title": "空章节", "content": "  "},
        ],
    }


def test_prepare_publish_defaults_and_chapter_selection():
    prepared = prepare_publish({"tags": "同人, 原创，CP、同人"}, _article())
    assert prepared["title"] == "测试文章"
    assert prepared["tags"] == ["同人", "原创", "CP"]
    assert prepared["mode"] == "assist"
    assert prepared["kind"] == "text"
    assert prepared["chapter_id"] is None
    assert prepared["html"] == "<p>第一段 <strong>粗</strong></p>\n<p>第二段</p>"
    assert prepared["warnings"]  # short-text warning from the community report

    chapter = prepare_publish({"mode": "draft", "chapter_id": 11}, _article())
    assert chapter["title"] == "章节一"
    assert chapter["content"] == "章节正文"
    assert chapter["chapter_id"] == 11
    assert chapter["html"] == "<p>章节正文</p>"


def test_prepare_publish_validates_title_tags_mode_and_unknown_options():
    long_title = "字" * 60
    prepared = prepare_publish({"title": long_title, "mode": "ASSIST"}, _article())
    assert prepared["title"] == "字" * 50
    assert prepared["title_truncated"] is True
    assert any("截断" in warning for warning in prepared["warnings"])

    with pytest.raises(ValueError):
        prepare_publish({"title": "   "}, _article())  # placeholder title is allowed
        prepare_publish({"mode": "nope"}, _article())
    for options in (
        {"mode": "nope"},
        {"kind": "long"},
        {"collection_id": 123},
        {"chapter_id": 999},
        {"chapter_id": "abc"},
        {"chapter_id": 12},  # empty chapter body
        {"tags": ",".join(f"tag{i}" for i in range(11))},
        {"tags": "x" * 21},
        {"no_such_option": 1},
    ):
        with pytest.raises(ValueError):
            prepare_publish(options, _article())
    with pytest.raises(ValueError):
        prepare_publish({}, None)
    with pytest.raises(ValueError):
        prepare_publish({}, {"id": 1, "title": "空", "content": "   ", "chapters": []})
    assert prepare_publish({"title": ""}, _article())["title"] == "无标题"


def test_prepare_publish_blocks_image_placeholders_in_auto_and_draft_modes():
    article = {
        "id": 5,
        "title": "带图文章",
        "content": "正文\n\n![图](images/a.png)",
        "chapters": [],
    }
    assist = prepare_publish({"mode": "assist"}, article)
    assert assist["images"] == 1
    assert "[图片：图]" in assist["html"]
    assert any("图片" in warning for warning in assist["warnings"])
    with pytest.raises(ValueError):
        prepare_publish({"mode": "auto"}, article)
    with pytest.raises(ValueError):
        prepare_publish({"mode": "draft"}, article)
    allowed = prepare_publish({"mode": "auto", "allow_image_placeholders": True}, article)
    assert allowed["mode"] == "auto"
    assert "[图片：图]" in allowed["html"]


# ---------------------------------------------------------------------------
# Migration 0007 / platform_links
# ---------------------------------------------------------------------------


def test_migration_0007_creates_platform_links(tmp_path):
    db = Database(tmp_path)
    db.initialize()
    assert db.fetch_one("PRAGMA user_version")["user_version"] == 7
    tables = {
        row["name"] for row in db.fetch_all("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert "platform_links" in tables
    assert "lofter_drafts_cache" in tables
    columns = {row["name"] for row in db.fetch_all("PRAGMA table_info(platform_links)")}
    assert {
        "platform",
        "remote_id",
        "remote_type",
        "article_id",
        "remote_title",
        "remote_updated_at",
        "url",
        "last_imported_at",
        "content_hash",
    }.issubset(columns)

    articles = ArticleService(db)
    article = articles.create("标题", "正文")
    db.execute(
        "INSERT INTO platform_links(platform, remote_id, remote_type, article_id, "
        "remote_title, remote_updated_at, url, last_imported_at, content_hash) "
        "VALUES ('lofter', '101', 'draft', ?, '标题', '', '', '2026-01-03T00:00:00+00:00', 'h')",
        (article["id"],),
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO platform_links(platform, remote_id, article_id) VALUES "
            "('lofter', '101', ?)",
            (article["id"],),
        )
    # The same remote id on another platform is allowed.
    db.execute(
        "INSERT INTO platform_links(platform, remote_id, article_id) VALUES ('other', '101', ?)",
        (article["id"],),
    )
    articles.delete(article["id"])
    link = db.fetch_one(
        "SELECT * FROM platform_links WHERE platform = 'lofter' AND remote_id = '101'"
    )
    assert link is not None and link["article_id"] is None
    # Old tables are untouched by 0007.
    assert db.fetch_one("SELECT COUNT(*) AS c FROM articles")["c"] == 0


# ---------------------------------------------------------------------------
# Helpers / availability
# ---------------------------------------------------------------------------


def _config(tmp_path) -> StoryConfig:
    return StoryConfig.model_validate(
        {
            "app": {"data_dir": str(tmp_path / "data"), "demo_mode": True},
            "llm": {"provider": "demo", "model": "local-demo"},
            "image": {"provider": "none", "auto_detect": False},
        }
    )


def _service(tmp_path, monkeypatch, *, available: bool = True, database: bool = True):
    monkeypatch.setattr(service_module, "_playwright_installed", lambda: available)
    monkeypatch.setattr(
        service_module, "detected_browsers", lambda: ["msedge"] if available else []
    )
    db = None
    if database:
        db = Database(tmp_path / "data")
        db.initialize()
    service = LofterService(_config(tmp_path), db)
    return service, db


def test_status_and_actions_degrade_gracefully_without_playwright(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch, available=False)
    try:
        status = service.status()
        assert status["available"] is False
        assert status["playwright_ready"] is False
        assert status["browser_available"] is False
        assert status["logged_in"] is False
        assert status["browser_running"] is False
        assert "pip install playwright" in status["message"]
        assert status["profile_dir"].endswith("browser-profile")
        assert status["diagnostics_dir"].endswith("diagnostics")
        for action in (
            service.open_login,
            service.check_login,
            service.logout,
            service.list_drafts,
        ):
            with pytest.raises(LofterUnavailableError):
                action()
        with pytest.raises(LofterUnavailableError):
            service.fetch_draft({"id": "1"})
        with pytest.raises(LofterUnavailableError):
            service.publish_article(1, {})
        assert not (tmp_path / "data" / "lofter" / "session.json").exists()
    finally:
        service.close()


def test_status_without_browser_reports_friendly_message(tmp_path, monkeypatch):
    monkeypatch.setattr(service_module, "_playwright_installed", lambda: True)
    monkeypatch.setattr(service_module, "detected_browsers", lambda: [])
    service = LofterService(_config(tmp_path), None)
    try:
        status = service.status()
        assert status["playwright_ready"] is True
        assert status["available"] is False
        assert "Edge" in status["message"] and "Chrome" in status["message"]
    finally:
        service.close()


def test_status_and_check_login_never_launch_a_browser(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch)

    def explode(*_args, **_kwargs):
        raise AssertionError("status/check_login must not launch a browser while logged out")

    monkeypatch.setattr(service, "_launch_context", explode)
    monkeypatch.setattr(service, "_ensure_context", explode)
    try:
        status = service.status()
        assert status["logged_in"] is False
        result = service.check_login()
        assert result["logged_in"] is False
        assert result["checked"] is False
        assert "未启动浏览器" in result["message"]
        with pytest.raises(LofterNotLoggedInError):
            service.list_drafts()
        with pytest.raises(LofterNotLoggedInError):
            service.fetch_draft({"id": "1"})
    finally:
        service.close()


def test_worker_thread_owns_commands_and_close_is_idempotent(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch, available=False)
    names = []
    caller = threading.current_thread().name

    def probe():
        names.append(threading.current_thread().name)
        return "ok"

    assert service._submit(probe) == "ok"
    assert names and names[0] == "storyloom-lofter"
    assert names[0] != caller
    service.close()
    service.close()
    assert service.closed is True
    with pytest.raises(LofterError):
        service._submit(probe)


def test_detected_browsers_order_and_env_override(tmp_path, monkeypatch):
    edge = tmp_path / "msedge.exe"
    chrome = tmp_path / "chrome.exe"
    edge.write_text("x", encoding="utf-8")
    chrome.write_text("x", encoding="utf-8")
    monkeypatch.setattr(
        service_module, "_browser_paths", lambda: {"msedge": [edge], "chrome": [chrome]}
    )
    monkeypatch.setattr(service_module, "_bundled_chromium", lambda: False)
    monkeypatch.delenv("STORYLOOM_LOFTER_CHANNEL", raising=False)
    assert detected_browsers() == ["msedge", "chrome"]
    monkeypatch.setenv("STORYLOOM_LOFTER_CHANNEL", "chrome")
    assert detected_browsers() == ["chrome", "msedge"]
    monkeypatch.setenv("STORYLOOM_LOFTER_CHANNEL", "chromium")
    assert detected_browsers() == ["msedge", "chrome"]
    # The real search paths stay plausible on this machine (may be empty).
    assert set(_browser_paths()) == {"msedge", "chrome"}


def test_helpers_sanitize_account_image_types_and_diagnostics(tmp_path, monkeypatch):
    assert _clean_account(
        {
            "blogName": "xinrenhome",
            "blogNickName": "蓝汐",
            "blogId": 123,
            "userId": 123,
            "bigAvaImg": "https://a/b.png",
        }
    ) == {
        "blog_name": "xinrenhome",
        "nick_name": "蓝汐",
        "blog_id": "123",
        "user_id": "123",
        "avatar": "https://a/b.png",
    }
    assert _clean_account(None) == {}
    assert _image_extension("https://x/a.png", "image/png", b"") == ".png"
    assert _image_extension("https://x/a", "image/jpeg", b"") == ".jpg"
    png = _image_extension("https://x/a.bin", "application/octet-stream", b"\x89PNG\r\n\x1a\nxx")
    assert png == ".png"
    assert _image_extension("https://x/a.gif", "application/octet-stream", b"GIF89a...") == ".gif"
    webp = _image_extension(
        "https://x/a.webp", "application/octet-stream", b"RIFF\x00\x00\x00\x00WEBP"
    )
    assert webp == ".webp"
    assert _image_extension("https://x/a.bin", "text/html", b"<html>") is None
    sanitized = _sanitize_for_diagnostics(
        {
            "Authorization": "Bearer top-secret",
            "token": "abc",
            "nested": {"cookie": "s=1", "title": "ok" * 200, "items": list(range(30))},
            "safe": "value",
        }
    )
    assert sanitized["Authorization"] == "<redacted>"
    assert sanitized["token"] == "<redacted>"
    assert sanitized["nested"]["cookie"] == "<redacted>"
    assert sanitized["nested"]["title"].endswith("…")
    assert sanitized["safe"] == "value"

    service, _db = _service(tmp_path, monkeypatch)
    try:
        path = service._write_diagnostics(
            "unit",
            pages=[
                {
                    "url": "https://www.lofter.com/front/draft",
                    "title": "草稿箱",
                    "text": "x" * 2000,
                }
            ],
            captures=[
                {
                    "url": "https://www.lofter.com/lpt/draft/list.do",
                    "method": "POST",
                    "status": 200,
                    "json": {
                        "meta": {"status": 200},
                        "token": "SUPER-SECRET-TOKEN",
                        "response": {"drafts": [{"draftId": 1, "title": "标题"}]},
                    },
                }
            ],
            dom_rows=[
                {
                    "text": "标题 2026-01-02",
                    "href": "https://www.lofter.com/x",
                    "time": "2026-01-02",
                }
            ],
            notes=["测试"],
        )
        assert path == str(service.diagnostics_path())
        raw = service.diagnostics_path().read_text(encoding="utf-8")
        assert "SUPER-SECRET-TOKEN" not in raw
        assert "Bearer" not in raw
        data = json.loads(raw)
        assert data["operation"] == "unit"
        assert data["network"][0]["url"].endswith("/lpt/draft/list.do")
        assert data["network"][0]["preview"]
        assert len(data["pages"][0]["text"]) == 600
    finally:
        service.close()


# ---------------------------------------------------------------------------
# Session cache / logout / import / publish plumbing (no real browser)
# ---------------------------------------------------------------------------


def test_publish_signal_helpers(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch)
    try:
        assert service._new_success_text("x 发布成功 y", "x y") == "发布成功"
        # A phrase that was already on the page before clicking is not a signal.
        assert service._new_success_text("已发布作品", "已发布作品") == ""
        assert service._new_failure_text("x 保存失败 请重试", "x") != ""
        assert service._new_failure_text("提交前提示", "提交前提示") == ""

        success = {
            "url": "https://www.lofter.com/lpt/post/publish.do",
            "method": "POST",
            "status": 200,
            "json": {"meta": {"status": 200}},
        }
        assert service._network_outcome([success], 0) == (
            "success",
            "https://www.lofter.com/lpt/post/publish.do",
        )
        rejected = {
            "url": "https://www.lofter.com/lpt/draft/save.do",
            "method": "POST",
            "status": 200,
            "json": {"meta": {"status": 400, "msg": "VALIDATION_FAILED"}},
        }
        assert service._network_outcome([rejected], 0) == ("error", "VALIDATION_FAILED")
        unrelated = {
            "url": "https://www.lofter.com/lpt/log/report.do",
            "method": "POST",
            "json": {"meta": {"status": 200}},
        }
        login = {
            "url": "https://www.lofter.com/lpt/account/login.do",
            "method": "POST",
            "json": {"meta": {"status": 200}},
        }
        get_request = {
            "url": "https://www.lofter.com/lpt/post/publish.do",
            "method": "GET",
            "json": {"meta": {"status": 200}},
        }
        assert service._network_outcome([unrelated, login, get_request], 0) == (None, "")
        # start_index limits the search to captures produced after the click.
        assert service._network_outcome([success], 1) == (None, "")

        assert service._is_login_url("https://www.lofter.com/front/login?target=x") is True
        assert service._is_login_url("https://www.lofter.com/#publish=text") is False
        service._drafts_page_url = "https://www.lofter.com/front/blog/draft"
        assert service._is_detail_url(service._drafts_page_url) is False
        assert service._is_detail_url("https://www.lofter.com/") is False
        assert service._is_detail_url("https://www.lofter.com/front/login") is False
        assert service._is_detail_url("https://www.lofter.com/front/post/abc") is True
        assert service._is_detail_url("") is False
    finally:
        service.close()


def test_session_cache_and_logout_clear_profile_without_browser(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch)
    try:
        service._write_session(True, {"blog_name": "xinrenhome", "nick_name": "蓝汐"})
        status = service.status()
        assert status["logged_in"] is True
        assert status["account"]["blog_name"] == "xinrenhome"
        marker = service.profile_dir / "Cookies"
        marker.write_text("dummy", encoding="utf-8")
        assert marker.is_file()

        result = service.logout()
        assert result["logged_in"] is False
        assert "已退出登录" in result["message"]
        assert not marker.exists()
        assert service.profile_dir.is_dir()  # recreated empty for the next login
        raw = service.session_path.read_text(encoding="utf-8")
        assert "Cookies" not in raw and "Authorization" not in raw
        assert service.status()["logged_in"] is False
    finally:
        service.close()


def test_fetch_draft_unknown_id_reports_readable_error(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch)
    try:
        with pytest.raises(ValueError):
            service.fetch_draft("does-not-exist")
        with pytest.raises(ValueError):
            service.import_drafts([{"title": "no id"}])
        # An unknown id supplied by callers becomes a per-item failure rather
        # than aborting the whole batch.
        articles = ArticleService(_db)
        results = service.import_drafts(["missing-id"], articles)
        assert results[0]["status"] == "failed"
        assert results[0]["remote_id"] == "missing-id"
    finally:
        service.close()


def test_import_drafts_is_idempotent_and_tracks_updates(tmp_path, monkeypatch):
    service, db = _service(tmp_path, monkeypatch)
    articles = ArticleService(db)
    state = {
        "101": {
            "title": "第一章 起风",
            "content": "第一段 <b>粗体</b>\n\n第二段",
        },
        "102": {"title": "第二章 落雨", "content": "第二章正文"},
    }
    calls = []

    def fake_fetch(reference):
        calls.append(reference["id"])
        if reference["id"] == "bad":
            raise LofterError("simulated fetch failure")
        item = state[reference["id"]]
        return {
            "id": reference["id"],
            "title": item["title"],
            "kind": "draft",
            "url": "https://www.lofter.com/blog/x/draft/" + reference["id"],
            "updated_at": "2026-01-02 10:00",
            "content": item["content"],
            "warnings": [],
        }

    monkeypatch.setattr(service, "_cmd_fetch_draft", fake_fetch)
    selected = [
        {"id": "101", "title": "第一章 起风"},
        {"id": "102", "title": "第二章 落雨"},
        {"id": "bad", "title": "坏草稿"},
    ]
    progress_log = []

    def progress(index, total, item):
        progress_log.append((index, total, item["remote_id"], item["status"]))

    first = service.import_drafts(selected, articles, progress=progress)
    assert [item["status"] for item in first] == ["imported", "imported", "failed"]
    assert first[0]["article_id"] and first[1]["article_id"]
    assert first[2]["article_id"] is None and "simulated fetch failure" in first[2]["error"]
    assert progress_log == [
        (1, 3, "101", "imported"),
        (2, 3, "102", "imported"),
        (3, 3, "bad", "failed"),
    ]
    article_one = articles.get(first[0]["article_id"])
    assert article_one["title"] == "第一章 起风"
    assert article_one["content"] == "第一段 <b>粗体</b>\n\n第二段"
    assert article_one["format"] == "markdown"
    links = db.fetch_all("SELECT * FROM platform_links ORDER BY remote_id")
    assert [(link["remote_id"], link["article_id"]) for link in links] == [
        ("101", first[0]["article_id"]),
        ("102", first[1]["article_id"]),
    ]
    assert links[0]["platform"] == "lofter"
    assert links[0]["remote_title"] == "第一章 起风"
    assert links[0]["url"].endswith("/draft/101")
    first_imported_at = links[0]["last_imported_at"]
    first_hash = links[0]["content_hash"]
    assert first_hash and first_imported_at

    # Re-importing unchanged drafts skips them and does not create duplicates.
    second = service.import_drafts(selected[:2], articles)
    assert [item["status"] for item in second] == ["skipped", "skipped"]
    assert [item["article_id"] for item in second] == [
        first[0]["article_id"],
        first[1]["article_id"],
    ]
    assert len(articles.list()) == 2
    link = db.fetch_one("SELECT * FROM platform_links WHERE remote_id = '101'")
    assert link["last_imported_at"] == first_imported_at
    assert link["content_hash"] == first_hash

    # Changed remote content updates the same StoryLoom article in place.
    state["101"] = {"title": "第一章 起风（修订）", "content": "修订后的正文"}
    third = service.import_drafts([selected[0]], articles)
    assert third[0]["status"] == "updated"
    assert third[0]["article_id"] == first[0]["article_id"]
    updated = articles.get(first[0]["article_id"])
    assert updated["title"] == "第一章 起风（修订）"
    assert updated["content"] == "修订后的正文"
    links = db.fetch_all("SELECT * FROM platform_links WHERE remote_id = '101'")
    assert len(links) == 1
    assert links[0]["article_id"] == first[0]["article_id"]
    assert links[0]["content_hash"] != first_hash
    assert len(articles.list()) == 2

    # Deleting the article leaves the link behind (article_id -> NULL) and a
    # later import recreates an article and rebinds the link.
    assert articles.delete(first[0]["article_id"]) is True
    orphan = db.fetch_one("SELECT * FROM platform_links WHERE remote_id = '101'")
    assert orphan["article_id"] is None
    fourth = service.import_drafts([selected[0]], articles)
    assert fourth[0]["status"] == "imported"
    assert fourth[0]["article_id"] != first[0]["article_id"]
    rebound = db.fetch_one("SELECT * FROM platform_links WHERE remote_id = '101'")
    assert rebound["article_id"] == fourth[0]["article_id"]
    assert len(articles.list()) == 2
    service.close()


def test_import_drafts_requires_database_or_article_service(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch, database=False)
    try:
        with pytest.raises(ValueError):
            service.import_drafts([{"id": "1"}])
        with pytest.raises(LofterError):
            service.publish_article(1, {"mode": "assist"})
    finally:
        service.close()


def test_draft_list_cache_roundtrip(tmp_path, monkeypatch):
    service, _db = _service(tmp_path, monkeypatch)
    try:
        assert service.cached_drafts() == []
        drafts = [
            {
                "id": "101",
                "title": "第一章",
                "kind": "draft",
                "updated_at": "2026-01-01T00:00:00+00:00",
                "url": "",
                "word_count": 12,
            },
            {
                "id": "102",
                "title": "",
                "kind": "long",
                "updated_at": "",
                "url": "https://www.lofter.com/front/post/x",
                "word_count": None,
            },
        ]
        service._submit(service._store_draft_cache, drafts)
        cached = {row["id"]: row for row in service.cached_drafts()}
        assert set(cached) == {"101", "102"}
        assert cached["101"]["title"] == "第一章"
        assert cached["101"]["word_count"] == 12
        assert cached["101"]["cached_at"]
        assert cached["102"]["url"] == "https://www.lofter.com/front/post/x"
        service._submit(service._store_draft_cache, [])
        assert service.cached_drafts() == []
    finally:
        service.close()


def test_import_drafts_reports_missing_cached_reference(tmp_path, monkeypatch):
    service, db = _service(tmp_path, monkeypatch)
    articles = ArticleService(db)
    try:
        results = service.import_drafts(["not-in-cache"], articles)
        assert results == [
            {
                "remote_id": "not-in-cache",
                "title": "",
                "status": "failed",
                "article_id": None,
                "error": "所选草稿已不在缓存中，请刷新草稿箱后重试。",
            }
        ]
    finally:
        service.close()


def test_publish_article_uses_latest_article_and_wraps_browser_failures(tmp_path, monkeypatch):
    service, db = _service(tmp_path, monkeypatch)
    articles = ArticleService(db)
    article = articles.create("原标题", "正文一\n\n正文二", fmt="markdown")
    captured = []

    def fake_publish(payload):
        captured.append(payload)
        return {
            "ok": True,
            "mode": payload["mode"],
            "status": "filled",
            "verified": True,
            "message": "已预填",
            "warnings": payload["warnings"],
            "url": "https://www.lofter.com/#publish=text",
        }

    monkeypatch.setattr(service, "_cmd_publish", fake_publish)
    result = service.publish_article(
        article["id"], {"mode": "assist", "title": "新标题", "tags": "同人, 原创"}
    )
    assert result["ok"] is True and result["status"] == "filled"
    assert captured and captured[0]["title"] == "新标题"
    assert captured[0]["tags"] == ["同人", "原创"]
    assert captured[0]["article_id"] == article["id"]
    assert captured[0]["html"] == "<p>正文一</p>\n<p>正文二</p>"

    # Latest content is read from the database at publish time.
    articles.update(article["id"], "原标题", "更新后的正文")
    service.publish_article(article["id"], {"mode": "draft"})
    assert captured[-1]["html"] == "<p>更新后的正文</p>"

    def failing_publish(payload):
        raise LofterError("browser exploded")

    monkeypatch.setattr(service, "_cmd_publish", failing_publish)
    failed = service.publish_article(article["id"], {"mode": "auto"})
    assert failed["ok"] is False
    assert failed["status"] == "failed"
    assert failed["error"] == "browser exploded"
    assert failed["title"] == "原标题"
    assert failed["article_id"] == article["id"]

    with pytest.raises(ValueError):
        service.publish_article(article["id"], {"kind": "long"})
    with pytest.raises(LofterError):
        service.publish_article(99999, {"mode": "assist"})
    with pytest.raises(ValueError):
        service.publish_article("not-an-int", {"mode": "assist"})
    service.close()
