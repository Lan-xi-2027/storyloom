"""Smoke test for the native LOFTER page with a fake LofterService.

The page is added to a real ``NativeApplication`` so the real ttk styles and
background/event pump are exercised, but no browser or Playwright is touched.
"""

from __future__ import annotations

import time
from pathlib import Path
from tkinter import messagebox

import pytest

# ruff: noqa: RUF001

# Minimal stand-in for the i18n entries the page will get from native/i18n.py.
# Unmapped keys fall back to the key itself, exactly like translate() does.
FAKE_ZH = {
    "lofter.accountBlog": "博客 {value}",
    "lofter.accountNick": "昵称 {value}",
    "lofter.accountId": "ID {value}",
    "lofter.browserOpen": "浏览器窗口已打开",
    "lofter.draftsCount": "{count} 篇草稿",
    "lofter.articleRef": "文章 #{id}",
    "lofter.diagnosticsPath": "诊断目录：{path}",
    "lofter.profilePath": "浏览器配置目录：{path}",
    "lofter.diagnosticsHint": "诊断信息：{path}",
    "lofter.importProgress": "正在导入 {current}/{total}：{title}",
    "lofter.importSummary": (
        "完成 {total} 篇：导入 {imported}，更新 {updated}，跳过 {skipped}，失败 {failed}"
    ),
    "lofter.importStatus.imported": "已导入",
    "lofter.publishSuccess": "成功：{message}",
    "lofter.publishFailedLine": "失败：{message}",
    "lofter.publishUrl": "地址：{url}",
    "lofter.publishWarnings": "注意事项：",
    "lofter.untitledDraft": "（无标题草稿）",
    "lofter.wholeArticle": "（整篇文章）",
    "lofter.modeAuto": "自动发布",
    "lofter.modeAssist": "仅预填",
    "lofter.modeDraft": "存为草稿",
    "lofter.kind.text": "文字",
    "lofter.kind.draft": "草稿",
    "lofter.updatedShort": "更新于 {time}",
    "lofter.wordsShort": "{count} 字",
    "lofter.chipLoggedIn": "已登录",
}


class FakeLofterService:
    def __init__(self, base: Path):
        self.diagnostics_dir = base / "lofter" / "diagnostics"
        self.profile_dir = base / "lofter" / "browser-profile"
        self.diagnostics_dir.mkdir(parents=True, exist_ok=True)
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.calls: list[object] = []
        self.logged_in = True
        self.closed = False
        self.drafts = [
            {
                "id": "101",
                "title": "第一章 起风",
                "updated_at": "2026-01-02T10:00:00+00:00",
                "kind": "draft",
                "url": "",
                "word_count": 1200,
            },
            {
                "id": "102",
                "title": "",
                "updated_at": "",
                "kind": "text",
                "url": "",
                "word_count": None,
            },
        ]

    def status(self):
        return {
            "available": True,
            "logged_in": self.logged_in,
            "browser_running": False,
            "account": {"blog_name": "xinrenhome", "nick_name": "蓝汐", "blog_id": "123"},
            "message": "已登录老福特。" if self.logged_in else "未登录老福特。",
            "diagnostics_dir": str(self.diagnostics_dir),
            "profile_dir": str(self.profile_dir),
        }

    def open_login(self, timeout=300.0):
        self.calls.append(("open_login", timeout))
        return {"ok": True, "logged_in": True, "account": {"nick_name": "蓝汐"}}

    def check_login(self):
        self.calls.append("check_login")
        return {**self.status(), "checked": True, "message": "登录有效。"}

    def logout(self):
        self.calls.append("logout")
        self.logged_in = False
        return {**self.status(), "message": "已退出登录。"}

    def list_drafts(self):
        self.calls.append("list_drafts")
        return [dict(item) for item in self.drafts]

    def import_drafts(self, selected, article_service=None, progress=None):
        self.calls.append(("import_drafts", [str(item.get("id")) for item in selected]))
        results = []
        for index, item in enumerate(selected, start=1):
            result = {
                "remote_id": str(item.get("id")),
                "title": str(item.get("title") or "").strip() or f"未命名草稿 {item.get('id')}",
                "status": "imported",
                "article_id": 100 + index,
                "error": "",
            }
            results.append(result)
            if progress is not None:
                progress(index, len(selected), dict(result))
        return results

    def publish_article(self, article_id, options=None):
        payload = dict(options or {})
        self.calls.append(("publish_article", article_id, payload))
        return {
            "ok": True,
            "mode": payload.get("mode"),
            "status": "filled",
            "verified": True,
            "filled": True,
            "title": payload.get("title"),
            "tags": payload.get("tags"),
            "warnings": ["示例警告"],
            "message": "已预填标题、正文和标签。请在浏览器里检查内容并点击发布。",
            "error": "",
            "url": "https://www.lofter.com/#publish=text",
            "article_id": article_id,
            "chapter_id": payload.get("chapter_id"),
        }

    def close(self):
        self.closed = True
        self.calls.append("close")


def _pump(app, predicate, timeout: float = 15.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.root.update()
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("timed out waiting for the background task")


def test_lofter_page_native_smoke(tmp_path, monkeypatch):
    pytest.importorskip("tkinter")
    from storyloom.desktop.config import desktop_config
    from storyloom.native.app import NativeApplication
    from storyloom.native.lofter import LofterPage
    from storyloom.native.widgets import get_text

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    dialogs: list[tuple] = []
    monkeypatch.setattr(messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(messagebox, "showwarning", lambda *a, **k: dialogs.append(("warning", a)))
    monkeypatch.setattr(messagebox, "showerror", lambda *a, **k: dialogs.append(("error", a)))
    monkeypatch.setattr(messagebox, "showinfo", lambda *a, **k: dialogs.append(("info", a)))

    app = None
    try:
        app = NativeApplication(desktop_config(demo=True))
        app.root.withdraw()
        app.PAGE_CLASSES["lofter"] = LofterPage
        real = getattr(app.runtime, "lofter", None)
        if real is not None and hasattr(real, "close"):
            real.close()
        fake = FakeLofterService(tmp_path / "fake-data")
        app.runtime.lofter = fake
        app.t = lambda key: FAKE_ZH.get(key, key)  # type: ignore[method-assign]

        app.show_page("lofter")
        app.root.update_idletasks()
        page = app.pages["lofter"]
        assert isinstance(page, LofterPage)
        assert page.account_chip.cget("text")  # localised chip text (or raw key before i18n merge)
        assert page.account_label.cget("text") == "蓝汐"
        assert "xinrenhome" in page.account_detail.cget("text")
        # The publish selector lists the demo article from runtime.articles_tree().
        assert page.article_combo.get()
        assert page.publish_title_var.get()
        assert page.import_button.instate(["disabled"])  # nothing selected yet

        # Draft box: refresh -> list rendered -> select all -> import.
        page.refresh_drafts()
        _pump(app, lambda: not page._busy["drafts"])
        assert [str(item["id"]) for item in page._drafts] == ["101", "102"]
        assert set(page._draft_vars) == {"101", "102"}
        assert "2" in page.drafts_count_label.cget("text")
        assert "未命名草稿" not in get_text(page.import_result)
        page.select_all_drafts()
        assert not page.import_button.instate(["disabled"])
        page.import_selected()
        _pump(app, lambda: not page._busy["import"])
        import_text = get_text(page.import_result)
        assert "第一章 起风" in import_text
        assert "#101" in import_text and "#102" in import_text
        import_calls = [
            call for call in fake.calls if isinstance(call, tuple) and call[0] == "import_drafts"
        ]
        assert import_calls and import_calls[-1][1] == ["101", "102"]

        # Publishing: title/tags/mode are passed through to the service.
        page.publish_title_var.set("新标题")
        page.publish_tags_var.set("同人, 原创")
        page.publish()
        _pump(app, lambda: not page._busy["publish"])
        publish_calls = [
            call for call in fake.calls if isinstance(call, tuple) and call[0] == "publish_article"
        ]
        assert publish_calls
        _name, article_id, options = publish_calls[-1]
        assert isinstance(article_id, int)
        assert options["title"] == "新标题"
        assert options["tags"] == "同人, 原创"
        assert options["mode"] == "assist"
        assert options["kind"] == "text"
        log_text = get_text(page.publish_log)
        assert "已预填标题" in log_text
        assert "示例警告" in log_text
        assert "https://www.lofter.com/#publish=text" in log_text
        assert "diagnostics" in log_text

        # Auto mode label maps to the "auto" option; chapter selector exists.
        page.mode_combo.set(page.t("lofter.modeAuto"))
        assert page._mode() == "auto"
        assert page.chapter_combo.get() == page.t("lofter.wholeArticle")

        # Logout clears drafts and flips the account state via the service result.
        page.logout()
        _pump(app, lambda: not page._busy["logout"])
        assert fake.logged_in is False
        assert page._drafts == []
        assert "logout" in fake.calls

        # Degrade gracefully when the runtime has no LOFTER service.
        app.runtime.lofter = None
        page.refresh_status()
        assert page._service() is None
        assert page.login_button.instate(["disabled"])
        assert page.refresh_button.instate(["disabled"])
        assert page.account_label.cget("text") == page.t("lofter.unavailableTitle")
        app.runtime.lofter = fake
        page.refresh_status()
        assert fake.logged_in is False  # page never invents a logged-in state

        # Closing the page must never close the shared runtime service.
        page.close()
        assert fake.closed is False
        assert "close" not in fake.calls
    finally:
        if app is not None:
            app.close()
