"""Thread-safe LOFTER integration backed by a dedicated Playwright thread.

Playwright's sync API is bound to the thread that created it.  The native Tk
pages run work on short-lived worker threads, so :class:`LofterService` owns a
long-lived daemon thread plus a command queue and futures.  Every public method
is thread-safe; ``status()`` never starts a browser.

Real browser automation is inherently best-effort: LOFTER has no public draft
or publish API, so the implementation combines the official login endpoints,
hover/click navigation, network-response heuristics and editor DOM access, and
records a redacted diagnostics summary for every scrape.  See
``data_dir/lofter/diagnostics/latest.json``.
"""

# 中文用户提示信息使用全角标点, 与项目其它中文模块一致.
# ruff: noqa: RUF001

from __future__ import annotations

import concurrent.futures
import contextlib
import hashlib
import html as html_lib
import importlib.util
import json
import os
import queue
import re
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from storyloom.config import StoryConfig
from storyloom.db import Database, utcnow
from storyloom.services.articles import ArticleService

from .convert import html_to_storyloom
from .drafts import (
    DRAFT_LINKS_JS,
    DRAFTS_DOM_JS,
    EDITOR_CANDIDATES_JS,
    drafts_from_dom_rows,
    drafts_from_payloads,
    find_content_in_payloads,
    merge_drafts,
    parse_page_state,
    pick_best_editor_candidate,
)
from .errors import (
    LofterError,
    LofterLoginTimeout,
    LofterNotLoggedInError,
    LofterUnavailableError,
)
from .publish import prepare_publish

LOFTER_HOME_URL = "https://www.lofter.com/"
LOFTER_LOGIN_URL = "https://www.lofter.com/front/login"
LOFTER_CREATOR_URL = "https://creator.lofter.com/front/"
LOFTER_PUBLISH_TEXT_URL = "https://www.lofter.com/#publish=text"
LOGIN_CHECK_URL = "https://www.lofter.com/loginCheck.do?allowNotSignIn=true"
#: Cookie names the official login page writes client-side after a successful login
#: (verified by reading the deployed login bundle, 2026-01): password/ID login sets
#: ``Authorization``; SMS login sets ``LOFTER-PHONE-LOGIN-AUTH``.
SESSION_COOKIE_NAMES = frozenset({"Authorization", "LOFTER-PHONE-LOGIN-AUTH"})
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_CAPTURES = 240
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_IMAGES = 80
_LOGIN_POLL_SECONDS = 1.5
_IMAGE_TYPES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
}
_ALLOWED_IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
_LOGIN_FORM_JS = """
() => {
  const inputs = Array.from(document.querySelectorAll('input'));
  return inputs.some((el) => {
    const ph = el.getAttribute('placeholder') || '';
    return /验证码|密码|LOFTER ID|手机号/.test(ph);
  });
}
"""
_READ_EDITOR_JS = """
() => {
  const sel = '[contenteditable="true"], [contenteditable=""]';
  const el = document.querySelector(sel) || document.body;
  return el ? (el.innerText || el.textContent || '') : '';
}
"""
_SET_EDITOR_HTML_JS = """
(payload) => {
  const sel = '[contenteditable="true"], [contenteditable=""]';
  const editor = document.querySelector(sel) || document.body;
  if (!editor) return { ok: false };
  try { editor.focus(); } catch (e) {}
  let inserted = false;
  try {
    document.execCommand('selectAll', false, null);
    document.execCommand('delete', false, null);
    inserted = document.execCommand('insertHTML', false, payload.html);
  } catch (e) { inserted = false; }
  if (!inserted) {
    editor.innerHTML = payload.html;
  }
  try {
    editor.dispatchEvent(new InputEvent('input', {
      bubbles: true, inputType: 'insertFromPaste', data: null,
    }));
    editor.dispatchEvent(new Event('change', { bubbles: true }));
  } catch (e) {}
  return { ok: true, inserted: !!inserted };
}
"""
_SET_EDITOR_INNERHTML_JS = """
(payload) => {
  const sel = '[contenteditable="true"], [contenteditable=""]';
  const editor = document.querySelector(sel) || document.body;
  if (!editor) return false;
  editor.innerHTML = payload.html;
  try {
    editor.dispatchEvent(new InputEvent('input', {
      bubbles: true, inputType: 'insertFromPaste', data: null,
    }));
    editor.dispatchEvent(new Event('change', { bubbles: true }));
  } catch (e) {}
  return true;
}
"""
_PAGE_TITLE_INPUT_JS = """
() => {
  const el = document.querySelector('input[placeholder*="标题"]');
  return el ? (el.value || '') : '';
}
"""
_MARK_BUTTONS_JS = r"""
() => {
  const visible = (el) => {
    try {
      const rect = el.getBoundingClientRect();
      return !!(rect.width && rect.height) && getComputedStyle(el).visibility !== 'hidden';
    } catch (e) { return false; }
  };
  const isEditor = (f) =>
    f.getAttribute('title') === 'editor' || /pc-publish\.html/i.test(f.getAttribute('src') || '');
  const iframes = Array.from(document.querySelectorAll('iframe'));
  const iframe = iframes.find((f) => visible(f) && isEditor(f));
  if (!iframe) return { ok: false, reason: 'no-iframe' };
  let root = iframe.parentElement;
  while (root && root !== document.body) {
    if (root.querySelector('input[placeholder*="标题"]')) break;
    root = root.parentElement;
  }
  if (!root || root === document.body) root = document.body;
  root.querySelectorAll('[data-sl-target]').forEach((el) => el.removeAttribute('data-sl-target'));
  let publishEl = null;
  let draftEl = null;
  const texts = [];
  const candidates = root.querySelectorAll('button, [role="button"], a, span');
  for (const el of candidates) {
    if (!visible(el)) continue;
    const txt = (el.innerText || el.textContent || '').trim();
    if (!txt || txt.length > 12) continue;
    texts.push(txt);
    if (!draftEl && /存为草稿|保存草稿/.test(txt) && !/发布/.test(txt)) draftEl = el;
    if (!publishEl && /^(发布|发布文章|发表|发表文章)$/.test(txt)) publishEl = el;
  }
  if (draftEl) draftEl.setAttribute('data-sl-target', 'draft');
  if (publishEl) publishEl.setAttribute('data-sl-target', 'publish');
  return { ok: true, draft: !!draftEl, publish: !!publishEl, texts: texts.slice(0, 80) };
}
"""
_MARK_CONFIRM_JS = r"""
() => {
  document.querySelectorAll('[data-sl-confirm]')
    .forEach((el) => {
      el.removeAttribute('data-sl-confirm');
      el.removeAttribute('data-sl-target');
    });
  const visible = (el) => {
    try {
      const rect = el.getBoundingClientRect();
      return !!(rect.width && rect.height) && getComputedStyle(el).visibility !== 'hidden';
    } catch (e) { return false; }
  };
  const allowed = new Set([
    '确认发布', '确认', '确定', '继续发布', '立即发布', '确认并发布', '确认提交', '仍要发布',
  ]);
  const nodes = Array.from(document.querySelectorAll('button, [role="button"], a, span'));
  for (const el of nodes) {
    if (el.closest('[data-sl-target]')) continue;
    if (!visible(el)) continue;
    const txt = (el.innerText || el.textContent || '').trim();
    if (!allowed.has(txt)) continue;
    el.setAttribute('data-sl-confirm', '1');
    el.setAttribute('data-sl-target', 'confirm');
    return { found: true, text: txt };
  }
  return { found: false };
}
"""
_SUCCESS_TEXT_RE = re.compile(
    r"发布成功|发表成功|已发布|发布完成|保存成功|已保存|已存入草稿|草稿已保存|提交成功|操作成功"
)
_FAILURE_TEXT_RE = re.compile(
    r"发布失败|保存失败|提交失败|VALIDATION_FAILED|请先登录|内容不能为空|不能少于|至少\s*\d+\s*字|标题不能为空"
)
_MUTATION_URL_RE = re.compile(r"(publish|post|draft|article|submit)", re.IGNORECASE)
_PAGE_SUFFIX_RE = re.compile(r"[?&#].*$")
_SENSITIVE_KEY_RE = re.compile(
    r"(?i)(cookie|token|secret|passw|passwd|pwd|authorization|session|ticket|signature|"
    r"credential|auth)"
)


# ---------------------------------------------------------------------------
# Module-level availability helpers (no Playwright import at module load)
# ---------------------------------------------------------------------------


def _playwright_installed() -> bool:
    try:
        return importlib.util.find_spec("playwright") is not None
    except (ImportError, ValueError):  # pragma: no cover - broken install
        return False


def _browser_paths() -> dict[str, list[Path]]:
    edge_suffix = Path("Microsoft") / "Edge" / "Application" / "msedge.exe"
    chrome_suffix = Path("Google") / "Chrome" / "Application" / "chrome.exe"
    edge: list[Path] = []
    chrome: list[Path] = []
    for env_name in ("PROGRAMFILES(X86)", "PROGRAMFILES", "LOCALAPPDATA"):
        base = os.environ.get(env_name)
        if base:
            edge.append(Path(base) / edge_suffix)
            chrome.append(Path(base) / chrome_suffix)
    edge.extend(
        Path(item)
        for item in (
            "/usr/bin/microsoft-edge",
            "/usr/bin/microsoft-edge-stable",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        )
    )
    chrome.extend(
        Path(item)
        for item in (
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        )
    )
    return {"msedge": edge, "chrome": chrome}


def _bundled_chromium() -> bool:
    home = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or ""
    if not home:
        return False
    root = Path(home) / ("ms-playwright" if os.name == "nt" else ".cache/ms-playwright")
    if not root.is_dir():
        return False
    patterns = (
        "chromium-*/chrome-win*/chrome.exe",
        "chromium-*/chrome-linux*/chrome",
        "chromium-*/chrome-mac*/Chromium.app/Contents/MacOS/Chromium",
        "chromium_headless_shell-*/*/headless_shell.exe",
        "chromium_headless_shell-*/*/headless_shell",
    )
    return any(next(root.glob(pattern), None) is not None for pattern in patterns)


def detected_browsers() -> list[str]:
    """Return the browser channels usable on this machine, in preference order."""
    paths = _browser_paths()
    found: list[str] = []
    if any(path.is_file() for path in paths.get("msedge", [])):
        found.append("msedge")
    if any(path.is_file() for path in paths.get("chrome", [])):
        found.append("chrome")
    if _bundled_chromium():
        found.append("chromium")
    override = os.environ.get("STORYLOOM_LOFTER_CHANNEL", "").strip().lower()
    if override in found:
        found.remove(override)
        found.insert(0, override)
    return found


def _is_lofter_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host == "lofter.com" or host.endswith(".lofter.com")


def _clean_account(data: Any) -> dict[str, str]:
    """Normalise the account fields returned by loginCheck / userSignedIn."""
    if not isinstance(data, dict):
        return {}
    mapping = {
        "blog_name": ("blogName", "blog_name"),
        "nick_name": ("blogNickName", "nick_name", "nickName", "blogName"),
        "blog_id": ("blogId", "blog_id"),
        "user_id": ("userId", "user_id", "blogId"),
        "avatar": ("bigAvaImg", "avatar", "bigAvatar"),
    }
    account: dict[str, str] = {}
    for target, keys in mapping.items():
        for key in keys:
            value = data.get(key)
            if value not in (None, ""):
                account[target] = str(value)[:300]
                break
    return account


def _sanitize_for_diagnostics(value: Any, depth: int = 0) -> Any:
    """Strip cookie/token-like fields and bound sizes for diagnostic summaries."""
    if depth > 6:
        return "…"
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for index, (key, item) in enumerate(value.items()):
            if index >= 40:
                cleaned["…"] = f"({len(value) - 40} more keys)"
                break
            text_key = str(key)
            if _SENSITIVE_KEY_RE.search(text_key):
                cleaned[text_key] = "<redacted>"
            else:
                cleaned[text_key] = _sanitize_for_diagnostics(item, depth + 1)
        return cleaned
    if isinstance(value, (list, tuple)):
        items = [_sanitize_for_diagnostics(item, depth + 1) for item in value[:25]]
        if len(value) > 25:
            items.append(f"…({len(value) - 25} more)")
        return items
    if isinstance(value, str):
        if len(value) > 240:
            return value[:240] + "…"
        return value
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:120]


def _strip_page_suffix(url: str) -> str:
    return _PAGE_SUFFIX_RE.sub("", url or "")


def _image_extension(url: str, content_type: str, body: bytes) -> str | None:
    """Return a safe image suffix based on content type, magic bytes or URL."""
    kind = (content_type or "").split(";")[0].strip().lower()
    if kind in _IMAGE_TYPES:
        return _IMAGE_TYPES[kind]
    if body.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if body.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if body[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if body[:4] == b"RIFF" and body[8:12] == b"WEBP":
        return ".webp"
    if body[:2] == b"BM":
        return ".bmp"
    suffix = Path(urlparse(url).path).suffix.lower()
    if suffix in _ALLOWED_IMAGE_SUFFIXES:
        return ".jpg" if suffix == ".jpeg" else suffix
    return None


def _rough_plain(value: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", value or "")
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def _expected_text(html: str, limit: int = 15) -> str:
    text = re.sub(r"<[^>]+>", "", html or "")
    text = re.sub(r"\s+", "", html_lib.unescape(text))
    return text[:limit]


# ---------------------------------------------------------------------------
# Worker thread
# ---------------------------------------------------------------------------


class _Worker:
    """Single daemon thread executing Playwright commands in order."""

    def __init__(self, name: str = "storyloom-lofter"):
        self._queue: queue.Queue[Any] = queue.Queue()
        self._thread = threading.Thread(target=self._run, name=name, daemon=True)
        self._closed = False
        self._thread.start()

    def submit(self, function: Callable[..., Any], *args: Any, timeout: float | None = None) -> Any:
        if self._closed:
            raise LofterError("老福特服务已关闭。")
        future: concurrent.futures.Future[Any] = concurrent.futures.Future()
        self._queue.put((function, args, future))
        return future.result(timeout=timeout)

    def is_worker_thread(self) -> bool:
        return threading.current_thread() is self._thread

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            function, args, future = item
            if not future.set_running_or_notify_cancel():
                continue
            try:
                result = function(*args)
            except BaseException as exc:  # forwarded to the caller's thread
                future.set_exception(exc)
            else:
                future.set_result(result)

    def close(self, timeout: float = 20.0) -> None:
        if self._closed:
            return
        self._closed = True
        self._queue.put(None)
        self._thread.join(timeout=timeout)


# ---------------------------------------------------------------------------
# Service
# ---------------------------------------------------------------------------


class LofterService:
    """LOFTER login, draft import and publishing through the user's own browser."""

    def __init__(self, config: StoryConfig, database: Database | None = None):
        self.config = config
        self.database = database
        self.articles = ArticleService(database) if database is not None else None
        self.demo_mode = bool(getattr(config.app, "demo_mode", False))
        self.data_dir = Path(config.data_dir)
        self.lofter_dir = self.data_dir / "lofter"
        self.profile_dir = self.lofter_dir / "browser-profile"
        self.diagnostics_dir = self.lofter_dir / "diagnostics"
        self.session_path = self.lofter_dir / "session.json"
        with contextlib.suppress(OSError):
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            self.diagnostics_dir.mkdir(parents=True, exist_ok=True)
        # Browser state is touched only on the worker thread; the two flags are
        # mirrored for status() on other threads.
        self._pw: Any = None
        self._context: Any = None
        self._headless: bool | None = None
        self._browser_channel = ""
        self._login_page: Any = None
        self._publish_page: Any = None
        self._drafts_page_url = ""
        self._last_drafts: dict[str, dict[str, Any]] = {}
        self._browser_running = False
        self._worker = _Worker()
        self._closed = False
        self._closing = threading.Event()
        self._session_lock = threading.Lock()

    # -- lifecycle ----------------------------------------------------------
    def close(self) -> None:
        """Close the browser and stop the worker thread (idempotent)."""
        if self._closed:
            return
        self._closed = True
        self._closing.set()
        try:
            self._worker.submit(self._shutdown, timeout=25)
        except Exception:
            pass
        finally:
            self._worker.close(timeout=15)

    def _shutdown(self) -> None:
        self._close_context()
        if self._pw is not None:
            with contextlib.suppress(Exception):
                self._pw.stop()
            self._pw = None

    def __del__(self):  # pragma: no cover - best-effort cleanup
        try:
            if not getattr(self, "_closed", True):
                self.close()
        except Exception:
            pass

    @property
    def closed(self) -> bool:
        return self._closed

    # -- session cache (never contains cookies or passwords) ----------------
    def _read_session(self) -> dict[str, Any]:
        with self._session_lock:
            try:
                raw = self.session_path.read_text(encoding="utf-8")
                data = json.loads(raw)
            except (OSError, ValueError):
                return {"logged_in": False, "account": {}, "checked_at": ""}
        if not isinstance(data, dict):
            return {"logged_in": False, "account": {}, "checked_at": ""}
        account = data.get("account")
        return {
            "logged_in": bool(data.get("logged_in")),
            "account": account if isinstance(account, dict) else {},
            "checked_at": str(data.get("checked_at") or ""),
        }

    def _write_session(self, logged_in: bool, account: dict[str, Any] | None = None) -> None:
        payload = {
            "logged_in": bool(logged_in),
            "account": account if isinstance(account, dict) else {},
            "checked_at": utcnow(),
        }
        with self._session_lock:
            try:
                temporary = self.session_path.with_suffix(".tmp")
                temporary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                temporary.replace(self.session_path)
            except OSError:
                return

    # -- status (never launches a browser) ----------------------------------
    def status(self) -> dict[str, Any]:
        """Return availability, cached login state and browser flags.

        This never starts Playwright or the browser; use :meth:`check_login`
        to actively verify a previously saved session.
        """
        playwright_ready = _playwright_installed()
        browsers = detected_browsers()
        available = playwright_ready and bool(browsers)
        session = self._read_session()
        logged_in = bool(session.get("logged_in"))
        if not playwright_ready:
            message = (
                "未安装 Playwright。请在 StoryLoom 的 Python 环境中执行"
                "「pip install playwright」后重启软件。"
            )
        elif not browsers:
            message = (
                "未检测到可用的浏览器。请安装 Microsoft Edge 或 Google Chrome，"
                "或执行「python -m playwright install chromium」。"
            )
        elif logged_in:
            message = "已登录老福特。"
        else:
            message = "未登录老福特。点击「登录老福特」会在官方登录页完成登录，软件不保存密码。"
        if self._browser_running:
            message += " 浏览器窗口已打开。"
        return {
            "available": available,
            "playwright_ready": playwright_ready,
            "browser_available": bool(browsers),
            "browsers": browsers,
            "logged_in": logged_in,
            "account": session.get("account") or {},
            "browser_running": bool(self._browser_running),
            "browser_headless": bool(self._headless) if self._browser_running else None,
            "profile_dir": str(self.profile_dir),
            "diagnostics_dir": str(self.diagnostics_dir),
            "session_path": str(self.session_path),
            "message": message,
            "demo_mode": self.demo_mode,
            "checked_at": str(session.get("checked_at") or ""),
        }

    # -- public browser commands --------------------------------------------
    def _submit(
        self, function: Callable[..., Any], *args: Any, timeout: float | None = None
    ) -> Any:
        if self._closed:
            raise LofterError("老福特服务已关闭。")
        if self._worker.is_worker_thread():
            return function(*args)
        try:
            return self._worker.submit(function, *args, timeout=timeout)
        except (LofterError, ValueError):
            raise
        except concurrent.futures.TimeoutError as exc:
            raise LofterError("老福特操作超时，请稍后重试并查看诊断目录里的 latest.json。") from exc
        except Exception as exc:
            raise LofterError(
                f"浏览器自动化出错（{type(exc).__name__}）：{str(exc)[:200]}。"
                "请查看诊断目录里的 latest.json。"
            ) from exc

    def open_login(self, timeout: float = 300.0) -> dict[str, Any]:
        """Open the official login page in a visible browser and wait for login.

        Returns ``{"ok": True, "logged_in": True, "account": {...}}`` once the
        session is detected.  The browser window stays open afterwards.
        """
        self._require_available()
        timeout = max(30.0, float(timeout))
        return self._submit(self._cmd_open_login, timeout, timeout=timeout + 90)

    def check_login(self) -> dict[str, Any]:
        """Actively verify the session (launches a headless browser if needed)."""
        self._require_available()
        outcome = self._submit(self._cmd_check_login, timeout=90)
        status = self.status()
        status.update(outcome)
        return status

    def logout(self) -> dict[str, Any]:
        """Close the browser, clear cookies and delete the dedicated profile."""
        self._require_available()
        self._submit(self._cmd_logout, timeout=60)
        status = self.status()
        status["message"] = "已退出登录，老福特会话与本地浏览器配置已清除。"
        return status

    def list_drafts(self) -> list[dict[str, Any]]:
        """Visit the draft box and return merged network/DOM draft rows."""
        self._require_available()
        return self._submit(self._cmd_list_drafts, timeout=300)

    def fetch_draft(self, draft: dict[str, Any] | str) -> dict[str, Any]:
        """Fetch one draft's body and convert it to StoryLoom markup."""
        self._require_available()
        reference = self._resolve_draft_ref(draft)
        return self._submit(self._cmd_fetch_draft, reference, timeout=180)

    def import_drafts(
        self,
        selected: list[dict[str, Any] | str],
        article_service: ArticleService | None = None,
        progress: Callable[[int, int, dict[str, Any]], None] | None = None,
    ) -> list[dict[str, Any]]:
        """Import selected drafts idempotently, returning one result per draft."""
        self._require_available()
        service = article_service or self.articles
        if service is None:
            raise ValueError("导入草稿需要文章数据库：请用 LofterService(config, database) 构造。")
        database = self.database or getattr(service, "db", None)
        if database is None:
            raise ValueError("导入草稿需要数据库连接（platform_links 表）。")
        references = [
            self._resolve_draft_ref(item, allow_missing=True) for item in (selected or [])
        ]
        timeout = 90 + 90 * max(1, len(references))
        return self._submit(
            self._cmd_import_drafts, references, service, database, progress, timeout=timeout
        )

    def publish_article(
        self, article_id: int, options: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Publish (or pre-fill) an article in the LOFTER "text" composer.

        Invalid input (unknown options, unsupported kind, empty body, image
        placeholders in auto/draft mode) raises ``ValueError``.  Browser-side
        failures are returned as ``{"ok": False, "status": "failed", ...}``.
        """
        self._require_available()
        if self.articles is None:
            raise LofterError("发布需要文章数据库：请用 LofterService(config, database) 构造。")
        try:
            identifier = int(article_id)
        except (TypeError, ValueError) as exc:
            raise ValueError("article_id 必须是整数。") from exc
        article = self.articles.get(identifier)
        if article is None:
            raise LofterError("找不到要发布的文章，可能已被删除，请刷新文章列表。")
        payload = prepare_publish(options, article)
        try:
            return self._submit(self._cmd_publish, payload, timeout=330)
        except LofterError as exc:
            base = self._base_publish_result(payload)
            base.update({"ok": False, "status": "failed", "error": str(exc)})
            return base
        except Exception as exc:  # defensive: never leak raw automation errors
            base = self._base_publish_result(payload)
            base.update(
                {
                    "ok": False,
                    "status": "failed",
                    "error": f"浏览器自动化出错（{type(exc).__name__}）：{str(exc)[:200]}",
                }
            )
            return base

    def diagnostics_path(self) -> Path:
        return self.diagnostics_dir / "latest.json"

    def cached_drafts(self) -> list[dict[str, Any]]:
        """Return the last listed drafts from ``lofter_drafts_cache`` (read-only).

        The cache is refreshed by :meth:`list_drafts`; it never contains
        content, cookies or tokens.
        """
        if self.database is None:
            return []
        try:
            return self.database.fetch_all(
                "SELECT remote_id AS id, title, kind, updated_at, url, word_count, "
                "cached_at FROM lofter_drafts_cache ORDER BY cached_at DESC, remote_id"
            )
        except Exception:
            return []

    # -- availability -------------------------------------------------------
    def _require_available(self) -> None:
        if self._closed:
            raise LofterError("老福特服务已关闭。")
        if not _playwright_installed():
            raise LofterUnavailableError(
                "未安装 Playwright，无法使用老福特登录/草稿/发布功能。"
                "请在 StoryLoom 的 Python 环境中执行「pip install playwright」后重启软件。"
            )
        if not detected_browsers():
            raise LofterUnavailableError(
                "未检测到可用的浏览器（Microsoft Edge / Google Chrome）。"
                "请安装其中之一，或执行「python -m playwright install chromium」后重试。"
            )

    # -- draft references ---------------------------------------------------
    def _resolve_draft_ref(
        self, draft: dict[str, Any] | str, *, allow_missing: bool = False
    ) -> dict[str, Any]:
        if isinstance(draft, dict):
            reference = dict(draft)
            remote_id = str(reference.get("id") or "").strip()
            if not remote_id:
                raise ValueError("草稿缺少 id，无法导入。")
            cached = self._last_drafts.get(remote_id)
            if cached:
                merged = dict(cached)
                merged.update({k: v for k, v in reference.items() if v not in (None, "")})
                reference = merged
            return reference
        remote_id = str(draft).strip()
        cached = self._last_drafts.get(remote_id)
        if cached is None:
            if allow_missing:
                return {
                    "id": remote_id,
                    "title": "",
                    "url": "",
                    "kind": "draft",
                    "updated_at": "",
                    "_missing": True,
                }
            raise ValueError(f"未找到草稿 {remote_id} 的信息，请先刷新草稿箱。")
        return dict(cached)

    # ------------------------------------------------------------------
    # Playwright plumbing (all methods below run on the worker thread)
    # ------------------------------------------------------------------
    def _close_context(self) -> None:
        context = self._context
        self._context = None
        self._login_page = None
        self._publish_page = None
        self._browser_running = False
        self._headless = None
        if context is not None:
            with contextlib.suppress(Exception):
                context.close()

    def _ensure_playwright(self) -> Any:
        if self._pw is not None:
            return self._pw
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover - broken installation
            raise LofterUnavailableError(
                "Playwright 无法加载，请重新安装：pip install playwright。"
            ) from exc
        try:
            self._pw = sync_playwright().start()
        except Exception as exc:
            self._pw = None
            raise LofterUnavailableError(f"Playwright 驱动启动失败：{str(exc)[:160]}") from exc
        return self._pw

    def _channel_order(self) -> list[str]:
        found = detected_browsers()
        order: list[str] = []
        override = os.environ.get("STORYLOOM_LOFTER_CHANNEL", "").strip().lower()
        if override in found:
            order.append(override)
        order.extend(name for name in found if name not in order)
        return order

    def _launch_context(self, headless: bool) -> None:
        self._ensure_playwright()
        order = self._channel_order()
        if not order:
            raise LofterUnavailableError(
                "未检测到可用的浏览器（Microsoft Edge / Google Chrome）。"
                "请安装其中之一，或执行「python -m playwright install chromium」后重试。"
            )
        errors: list[str] = []
        for name in order:
            channel = None if name == "chromium" else name
            kwargs: dict[str, Any] = {
                "user_data_dir": str(self.profile_dir),
                "headless": headless,
                "locale": "zh-CN",
                "user_agent": USER_AGENT,
                "no_viewport": True,
                "accept_downloads": False,
                "args": ["--start-maximized"],
            }
            if channel:
                kwargs["channel"] = channel
            try:
                context = self._pw.chromium.launch_persistent_context(**kwargs)
            except Exception as exc:
                errors.append(f"{name}: {type(exc).__name__}")
                continue
            self._context = context
            self._headless = headless
            self._browser_channel = name
            self._browser_running = True
            with contextlib.suppress(Exception):
                context.on("close", lambda _ctx=None: self._on_context_closed())
            return
        raise LofterUnavailableError(
            "无法启动浏览器（已尝试："
            + "、".join(errors)
            + "）。请确认 Edge/Chrome 可以正常打开，且浏览器配置目录未被其他程序占用。"
        )

    def _on_context_closed(self) -> None:
        self._context = None
        self._login_page = None
        self._publish_page = None
        self._browser_running = False
        self._headless = None

    def _ensure_context(self, headless: bool) -> None:
        """Reuse a running context; relaunch if needed (headless -> headed upgrade)."""
        context = self._context
        if context is not None:
            try:
                alive = len(context.pages) >= 0  # raises when the browser was closed
            except Exception:
                alive = False
            if alive:
                if headless or self._headless is False:
                    return
                # Running headless but a visible window is needed: relaunch.
                self._close_context()
            else:
                self._on_context_closed()
        self._launch_context(headless=headless)

    def _session_cookies(self) -> bool:
        if self._context is None:
            return False
        try:
            cookies = self._context.cookies("https://www.lofter.com/")
        except Exception:
            return False
        return any(str(cookie.get("name") or "") in SESSION_COOKIE_NAMES for cookie in cookies)

    def _login_check_request(self) -> dict[str, str] | None:
        """Call the official loginCheck endpoint; returns account or ``None``."""
        context = self._context
        if context is None:
            return None
        try:
            response = context.request.get(LOGIN_CHECK_URL, timeout=15000)
            payload = response.json()
        except Exception:
            return None
        if not isinstance(payload, dict):
            return None
        meta = payload.get("meta") or {}
        body = payload.get("response")
        if isinstance(meta, dict) and str(meta.get("status")) == "200" and isinstance(body, dict):
            return _clean_account(body)
        return None

    def _page_account(self, page: Any) -> dict[str, str] | None:
        if page is None:
            return None
        script = """
        () => {
          const u = window.userSignedIn;
          if (!u || u.signState !== 'in') return null;
          return {
            blogName: u.blogName || '', blogNickName: u.blogNickName || '',
            blogId: String(u.blogId || u.userId || ''), userId: String(u.userId || u.blogId || ''),
            bigAvaImg: u.bigAvaImg || ''
          };
        }
        """
        try:
            data = page.evaluate(script)
        except Exception:
            return None
        return _clean_account(data) if isinstance(data, dict) else None

    def _poll_login(self, page: Any) -> dict[str, str] | None:
        account = self._login_check_request()
        if account is not None:
            return account
        if self._session_cookies():
            dom_account = self._page_account(page)
            if dom_account is not None:
                return dom_account
            # The login bundle writes the Authorization cookie only after a
            # successful login; trust it even if DOM/global state is not ready.
            return {}
        return None

    def _session_valid(self, page: Any = None) -> bool:
        """Verify the session, falling back to the cookie when the check fails."""
        if self._login_check_request() is not None:
            return True
        if self._session_cookies():
            return self._page_account(page) is not None or not _login_check_available(self._context)
        return False

    def _cmd_open_login(self, timeout: float) -> dict[str, Any]:
        self._ensure_context(headless=False)
        page = self._login_page
        if page is None or page.is_closed():
            page = self._context.new_page()
            self._login_page = page
        try:
            page.goto(LOFTER_LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        except Exception as exc:
            raise LofterError(f"打开老福特登录页失败：{str(exc)[:160]}") from exc
        deadline = time.time() + timeout
        while time.time() < deadline and not self._closing.is_set():
            if page.is_closed():
                raise LofterError("浏览器窗口被关闭，登录未完成。请重新点击「登录老福特」。")
            account = self._poll_login(page)
            if account is not None:
                self._write_session(True, account)
                message = "已登录老福特。"
                if not account:
                    message = "已检测到老福特登录会话。"
                return {
                    "ok": True,
                    "logged_in": True,
                    "account": account,
                    "message": message,
                    "url": page.url,
                }
            try:
                page.wait_for_timeout(int(_LOGIN_POLL_SECONDS * 1000))
            except Exception:
                time.sleep(_LOGIN_POLL_SECONDS)
        if self._closing.is_set():
            raise LofterError("老福特服务正在关闭，等待登录已取消。")
        self._write_diagnostics(
            "open_login",
            pages=[{"url": page.url, "title": self._safe_title(page), "text": ""}],
            notes=["等待登录超时"],
        )
        raise LofterLoginTimeout(
            f"等待登录超时（{int(timeout)} 秒）。如果你已完成登录，请点击「检测登录状态」；"
            "否则再次点击「登录老福特」继续。"
        )

    def _cmd_check_login(self) -> dict[str, Any]:
        cached = self._read_session()
        if self._context is None and not cached.get("logged_in"):
            return {
                "logged_in": False,
                "account": {},
                "checked": False,
                "message": "尚未登录老福特，未启动浏览器。请点击「登录老福特」。",
            }
        self._ensure_context(headless=True)
        page = (
            self._login_page
            if self._login_page is not None and not self._login_page.is_closed()
            else None
        )
        account = self._poll_login(page)
        if account is not None:
            self._write_session(True, account)
            return {
                "logged_in": True,
                "account": account,
                "checked": True,
                "message": "登录有效（已通过老福特 loginCheck 检测）。",
            }
        self._write_session(False, {})
        return {
            "logged_in": False,
            "account": {},
            "checked": True,
            "message": "登录已失效或尚未完成，请重新点击「登录老福特」。",
        }

    def _cmd_logout(self) -> None:
        self._close_context()
        self._write_session(False, {})
        profile = self.profile_dir
        lofter_root = self.lofter_dir.resolve()
        try:
            resolved = profile.resolve()
        except OSError:
            resolved = profile
        if resolved.parent != lofter_root:  # safety: only ever delete our own profile
            raise LofterError("拒绝删除浏览器配置目录：路径不在 StoryLoom 的老福特目录内。")
        if profile.exists():
            for _attempt in range(6):
                try:
                    shutil.rmtree(profile)
                    break
                except OSError:
                    time.sleep(0.5)
            else:
                raise LofterError(
                    "无法删除浏览器配置目录，可能仍有 Edge/Chrome 进程占用。"
                    "请关闭老福特浏览器窗口后重试，或在登录页手动退出登录。"
                )
        with contextlib.suppress(OSError):
            profile.mkdir(parents=True, exist_ok=True)

    # -- diagnostics --------------------------------------------------------
    def _write_diagnostics(
        self,
        operation: str,
        *,
        pages: list[dict[str, Any]] | None = None,
        captures: list[dict[str, Any]] | None = None,
        dom_rows: list[dict[str, Any]] | None = None,
        notes: list[str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> str:
        summary: dict[str, Any] = {
            "operation": operation,
            "captured_at": utcnow(),
            "pages": [
                {
                    "url": str(page.get("url") or "")[:400],
                    "title": str(page.get("title") or "")[:200],
                    "text": str(page.get("text") or "")[:600],
                }
                for page in (pages or [])
            ],
            "network": [],
            "dom_rows": [
                {
                    "text": str(row.get("text") or "")[:160],
                    "href": str(row.get("href") or "")[:240],
                    "time": str(row.get("time") or "")[:60],
                }
                for row in (dom_rows or [])[:25]
            ],
            "notes": [str(note)[:240] for note in (notes or [])][:40],
        }
        for capture in (captures or [])[-40:]:
            data = capture.get("json")
            entry: dict[str, Any] = {
                "url": str(capture.get("url") or "")[:300],
                "method": str(capture.get("method") or ""),
                "status": capture.get("status"),
            }
            if isinstance(data, dict):
                entry["json_keys"] = [str(key) for key in list(data.keys())[:30]]
                preview = json.dumps(_sanitize_for_diagnostics(data), ensure_ascii=False)
            elif isinstance(data, list):
                entry["json_keys"] = [f"list[{len(data)}]"]
                preview = json.dumps(_sanitize_for_diagnostics(data[:5]), ensure_ascii=False)
            else:
                preview = str(capture.get("text") or "")[:200]
            entry["preview"] = preview[:200]
            summary["network"].append(entry)
        if extra:
            summary["result"] = _sanitize_for_diagnostics(extra)
        target = self.diagnostics_dir / "latest.json"
        try:
            self.diagnostics_dir.mkdir(parents=True, exist_ok=True)
            temporary = target.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8"
            )
            temporary.replace(target)
        except OSError:
            return str(target)
        return str(target)

    # -- page helpers -------------------------------------------------------
    @staticmethod
    def _is_login_url(url: str) -> bool:
        return "/front/login" in (url or "") or urlparse(url or "").path in {"/login"}

    def _goto(self, page: Any, url: str, notes: list[str], timeout: int = 45000) -> bool:
        try:
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
        except Exception as exc:
            notes.append(f"打开页面失败：{urlparse(url).path or '/'}（{type(exc).__name__}）")
            return False
        return True

    @staticmethod
    def _safe_title(page: Any) -> str:
        try:
            return (page.title() or "")[:200]
        except Exception:
            return ""

    @staticmethod
    def _body_text(page: Any, limit: int = 8000) -> str:
        try:
            return (page.inner_text("body", timeout=4000) or "")[:limit]
        except Exception:
            return ""

    @staticmethod
    def _page_url(page: Any) -> str:
        try:
            return str(page.url or "")
        except Exception:
            return ""

    def _diagnostic_page(self, page: Any, limit: int = 600) -> dict[str, str]:
        return {
            "url": self._page_url(page),
            "title": self._safe_title(page),
            "text": self._body_text(page, limit),
        }

    def _attach_capture(self, page: Any, captures: list[dict[str, Any]]) -> None:
        def on_response(response: Any) -> None:
            try:
                if len(captures) >= MAX_CAPTURES:
                    return
                url = response.url
                if not _is_lofter_url(url):
                    return
                content_type = (response.headers.get("content-type") or "").lower()
                has_json = "json" in content_type
                if not (has_json or re.search(r"/(?:api|lpt|front|draft|post|blog)/", url)):
                    return
                if not has_json and not re.search(r"\.(?:api|do)(?:$|\?)|/(?:api|lpt)/", url):
                    return
                body = response.text()
                if len(body) > MAX_JSON_BYTES:
                    return
                try:
                    data: Any = json.loads(body)
                except ValueError:
                    data = None
                try:
                    method = response.request.method
                except Exception:
                    method = ""
                captures.append(
                    {
                        "url": _strip_page_suffix(url),
                        "method": method,
                        "status": response.status,
                        "json": data,
                        "text": body[:1500] if data is None else "",
                    }
                )
            except Exception:
                return

        with contextlib.suppress(Exception):
            page.on("response", on_response)

    # -- draft box navigation ----------------------------------------------
    def _click_first_visible(
        self, page: Any, locators: list[Any], notes: list[str], label: str
    ) -> bool:
        for locator in locators:
            try:
                count = locator.count()
            except Exception:
                continue
            for index in range(min(count, 8)):
                candidate = locator.nth(index)
                try:
                    if not candidate.is_visible():
                        continue
                except Exception:
                    continue
                try:
                    candidate.click(timeout=4000)
                except Exception as exc:
                    notes.append(f"点击入口失败（{label}）：{type(exc).__name__}")
                    continue
                notes.append(f"已点击入口：{label}")
                with contextlib.suppress(Exception):
                    page.wait_for_load_state("domcontentloaded", timeout=15000)
                page.wait_for_timeout(1800)
                return True
        return False

    def _draft_entry_locators(self, page: Any) -> list[Any]:
        return [
            page.locator("a:visible", has_text=re.compile("草稿箱")),
            page.get_by_text("草稿箱", exact=True),
            page.locator("a:visible", has_text=re.compile("^草稿$")),
            page.get_by_text("草稿", exact=True),
        ]

    def _hover_and_find_draft_box(self, page: Any, notes: list[str]) -> bool:
        for hover_text in ("写文", "发布", "创作", "作品"):
            locator = page.get_by_text(hover_text, exact=True)
            try:
                count = locator.count()
            except Exception:
                count = 0
            if count == 0:
                continue
            for index in range(min(count, 4)):
                try:
                    locator.nth(index).hover(timeout=2500)
                    page.wait_for_timeout(900)
                except Exception:
                    continue
                if self._click_first_visible(
                    page, self._draft_entry_locators(page), notes, f"悬停「{hover_text}」→ 草稿箱"
                ):
                    return True
        return False

    def _goto_drafts_page(self, page: Any, notes: list[str]) -> bool:
        """Navigate to the draft box; returns True when an entry was clicked."""
        self._goto(page, LOFTER_HOME_URL, notes)
        if self._is_login_url(self._page_url(page)):
            raise LofterNotLoggedInError(
                "老福特尚未登录或登录已过期。请先点击「登录老福特（打开浏览器）」完成登录。"
            )
        page.wait_for_timeout(2500)
        # 1) A directly visible "草稿箱" entry (e.g. on creator pages).
        if self._click_first_visible(page, self._draft_entry_locators(page), notes, "草稿箱"):
            return True
        # 2) The home page hides it behind the "写文" hover menu.
        if self._hover_and_find_draft_box(page, notes):
            return True
        # 3) Creator centre (verified to exist; redirects to login when signed out).
        self._goto(page, LOFTER_CREATOR_URL, notes)
        if self._is_login_url(self._page_url(page)):
            raise LofterNotLoggedInError(
                "老福特尚未登录或登录已过期。请先点击「登录老福特（打开浏览器）」完成登录。"
            )
        page.wait_for_timeout(2500)
        if self._click_first_visible(
            page, self._draft_entry_locators(page), notes, "创作中心草稿箱"
        ):
            return True
        if self._hover_and_find_draft_box(page, notes):
            return True
        try:
            links = page.evaluate(DRAFT_LINKS_JS) or []
        except Exception:
            links = []
        if links:
            notes.append(
                "页面入口候选：" + "、".join(str(item.get("text") or "") for item in links[:10])
            )
        notes.append("未找到「草稿箱」入口（可能页面尚未加载完或老福特已改版）")
        return False

    def _click_next_page(self, page: Any, notes: list[str]) -> bool:
        for text in ("下一页", "加载更多", "查看更多", "下页"):
            locator = page.get_by_text(text, exact=True)
            try:
                count = locator.count()
            except Exception:
                count = 0
            for index in range(min(count, 3)):
                candidate = locator.nth(index)
                try:
                    if not candidate.is_visible():
                        continue
                    candidate.click(timeout=3000)
                except Exception:
                    continue
                notes.append(f"已点击分页：{text}")
                with contextlib.suppress(Exception):
                    page.wait_for_load_state("domcontentloaded", timeout=12000)
                page.wait_for_timeout(1600)
                return True
        return False

    def _collect_scroll(
        self, page: Any, captures: list[dict[str, Any]], notes: list[str]
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()

        def grab() -> None:
            try:
                fresh = page.evaluate(DRAFTS_DOM_JS) or []
            except Exception:
                fresh = []
            for row in fresh:
                if not isinstance(row, dict):
                    continue
                key = str(row.get("text") or "")[:120] + "|" + str(row.get("time") or "")
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)

        grab()
        last_rows = len(rows)
        last_captures = len(captures)
        for _round in range(4):
            with contextlib.suppress(Exception):
                page.evaluate(
                    "() => window.scrollTo(0, Math.max(document.body.scrollHeight, "
                    "document.documentElement.scrollHeight))"
                )
            page.wait_for_timeout(1600)
            clicked = self._click_next_page(page, notes)
            if clicked:
                page.wait_for_timeout(1400)
            grab()
            if len(rows) == last_rows and len(captures) == last_captures and not clicked:
                break
            last_rows, last_captures = len(rows), len(captures)
        return rows

    def _cmd_list_drafts(self) -> list[dict[str, Any]]:
        if self._context is None and not self._read_session().get("logged_in"):
            raise LofterNotLoggedInError(
                "尚未登录老福特。请先点击「登录老福特（打开浏览器）」完成登录。"
            )
        self._ensure_context(headless=True)
        page = self._context.new_page()
        captures: list[dict[str, Any]] = []
        self._attach_capture(page, captures)
        notes: list[str] = []
        rows: list[dict[str, Any]] = []
        drafts: list[dict[str, Any]] = []
        try:
            reached = self._goto_drafts_page(page, notes)
            url = self._page_url(page)
            if self._is_login_url(url):
                self._write_session(False, {})
                raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再刷新草稿箱。")
            page.wait_for_timeout(2200)
            if self._is_login_url(self._page_url(page)):
                self._write_session(False, {})
                raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再刷新草稿箱。")
            rows = self._collect_scroll(page, captures, notes)
            if reached and self._page_url(page):
                self._drafts_page_url = self._page_url(page)
            network_drafts = drafts_from_payloads(captures)
            dom_drafts = drafts_from_dom_rows(rows) if reached else []
            drafts = merge_drafts(network_drafts, dom_drafts)
            self._last_drafts = {str(draft["id"]): draft for draft in drafts}
            self._store_draft_cache(drafts)
            notes.append(
                f"入口到达={reached}；网络草稿={len(network_drafts)}；DOM 草稿={len(dom_drafts)}；"
                f"合并后={len(drafts)}"
            )
            self._write_diagnostics(
                "list_drafts",
                pages=[
                    {
                        "url": self._page_url(page),
                        "title": self._safe_title(page),
                        "text": self._body_text(page),
                    }
                ],
                captures=captures,
                dom_rows=rows,
                notes=notes,
            )
            return drafts
        finally:
            with contextlib.suppress(Exception):
                page.close()

    def _store_draft_cache(self, drafts: list[dict[str, Any]]) -> None:
        """Best-effort refresh of the offline draft-list cache (never raises)."""
        database = self.database
        if database is None:
            return
        now = utcnow()
        try:
            with database.transaction() as connection:
                connection.execute("DELETE FROM lofter_drafts_cache")
                connection.executemany(
                    "INSERT OR REPLACE INTO lofter_drafts_cache(remote_id, title, kind, "
                    "updated_at, url, word_count, cached_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            str(draft.get("id") or ""),
                            str(draft.get("title") or ""),
                            str(draft.get("kind") or ""),
                            str(draft.get("updated_at") or ""),
                            str(draft.get("url") or ""),
                            draft.get("word_count")
                            if isinstance(draft.get("word_count"), int)
                            else None,
                            now,
                        )
                        for draft in drafts
                        if draft.get("id") is not None
                    ],
                )
        except Exception:
            return

    # -- draft content extraction ------------------------------------------
    def _is_detail_url(self, url: str) -> bool:
        candidate = (url or "").strip()
        if not candidate:
            return False
        if candidate in {self._drafts_page_url, LOFTER_HOME_URL, LOFTER_HOME_URL.rstrip("/")}:
            return False
        if self._is_login_url(candidate):
            return False
        parsed = urlparse(candidate)
        if not (parsed.hostname or "").lower().endswith("lofter.com"):
            return False
        return parsed.path not in {"", "/", "/front", "/front/"}

    def _find_editor_iframe(self, page: Any) -> Any:
        try:
            handles = page.query_selector_all("iframe")
        except Exception:
            return None
        fallback = None
        for handle in handles:
            try:
                if not handle.is_visible():
                    continue
                title = handle.get_attribute("title") or ""
                src = handle.get_attribute("src") or ""
                element_id = handle.get_attribute("id") or ""
                if (
                    title == "editor"
                    or "pc-publish" in src.lower()
                    or element_id == "baidu_editor_0"
                ):
                    return handle
                haystack = f"{title} {src} {element_id}".lower()
                if fallback is None and any(word in haystack for word in ("editor", "ueditor")):
                    fallback = handle
            except Exception:
                continue
        return fallback

    def _wait_for_editor_iframe(self, page: Any, timeout_ms: int = 8000) -> Any:
        deadline = time.time() + timeout_ms / 1000.0
        while time.time() < deadline:
            iframe = self._find_editor_iframe(page)
            if iframe is not None:
                return iframe
            try:
                page.wait_for_timeout(400)
            except Exception:
                time.sleep(0.4)
        return None

    def _extract_best_content(
        self, page: Any, captures: list[dict[str, Any]], draft_id: str
    ) -> dict[str, Any] | None:
        payloads: list[dict[str, Any]] = list(captures)
        try:
            html = page.content()
        except Exception:
            html = ""
        payloads.extend(parse_page_state(html))
        payload_best: dict[str, Any] | None = None
        target = str(draft_id or "").strip()
        if target and not target.startswith("dom:"):
            payload_best = find_content_in_payloads(payloads, target)
        if payload_best is None:
            filtered = [
                payload
                for payload in payloads
                if str(payload.get("url") or "").startswith("page:")
                or re.search(r"draft|post|article|edit|detail", str(payload.get("url") or ""), re.I)
            ]
            payload_best = find_content_in_payloads(filtered, None)

        dom_candidates: list[dict[str, Any]] = []
        with contextlib.suppress(Exception):
            dom_candidates.extend(page.evaluate(EDITOR_CANDIDATES_JS) or [])
        try:
            frames = list(page.frames)
        except Exception:
            frames = []
        main_frame = getattr(page, "main_frame", None)
        for frame in frames:
            if main_frame is not None and frame is main_frame:
                continue
            try:
                frame_candidates = frame.evaluate(EDITOR_CANDIDATES_JS) or []
            except Exception:
                continue
            if not frame_candidates:
                continue
            weight = 30000
            try:
                element = frame.frame_element()
                title_attr = element.get_attribute("title") or ""
                src_attr = element.get_attribute("src") or ""
                id_attr = element.get_attribute("id") or ""
                if title_attr == "editor" or "pc-publish" in src_attr or "baidu_editor" in id_attr:
                    weight = 80000
            except Exception:
                weight = 30000
            for candidate in frame_candidates:
                if isinstance(candidate, dict):
                    merged = dict(candidate)
                    merged["weight"] = int(merged.get("weight") or 0) + weight
                    dom_candidates.append(merged)
        dom_best = pick_best_editor_candidate(dom_candidates)

        chosen: dict[str, Any] | None = None
        if payload_best is not None:
            chosen = {
                "content": payload_best.get("content") or "",
                "source": "network:" + str(payload_best.get("field") or ""),
                "origin": "network",
                "digest_only": bool(payload_best.get("digest_only")),
            }
        if dom_best is not None:
            dom_plain_len = len(_rough_plain(dom_best["html"]))
            if chosen is None:
                chosen = {
                    "content": dom_best["html"],
                    "source": "dom:" + str(dom_best.get("source") or ""),
                    "origin": "dom",
                    "digest_only": False,
                }
            else:
                payload_plain_len = max(len(_rough_plain(chosen["content"])), 1)
                prefer_dom = (chosen["digest_only"] and dom_plain_len >= payload_plain_len) or (
                    not chosen["digest_only"] and dom_plain_len > 2 * payload_plain_len
                )
                if prefer_dom:
                    chosen = {
                        "content": dom_best["html"],
                        "source": "dom:" + str(dom_best.get("source") or ""),
                        "origin": "dom",
                        "digest_only": False,
                    }
        return chosen

    def _make_image_resolver(self, page_url: str, notes: list[str]) -> Callable[[str, str], str]:
        state = {"count": 0}

        def resolve(src: str, alt: str) -> str:
            if state["count"] >= MAX_IMAGES:
                notes.append(f"图片超过 {MAX_IMAGES} 张，超出的图片保留远程 URL。")
                return ""
            absolute = urljoin(page_url or LOFTER_HOME_URL, src)
            if not absolute.startswith(("http://", "https://")):
                return ""
            try:
                response = self._context.request.get(
                    absolute,
                    headers={"Referer": page_url or LOFTER_HOME_URL},
                    timeout=20000,
                )
                if not response.ok:
                    return ""
                body = response.body()
                content_type = response.headers.get("content-type") or ""
            except Exception:
                return ""
            if not body or len(body) > MAX_IMAGE_BYTES:
                return ""
            suffix = _image_extension(absolute, content_type, body)
            if suffix is None:
                return ""
            digest = hashlib.sha256(body).hexdigest()[:16]
            relative = f"images/lofter/{digest}{suffix}"
            target = self.data_dir / relative
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if not target.is_file() or target.stat().st_size != len(body):
                    target.write_bytes(body)
            except OSError:
                return ""
            state["count"] += 1
            return relative

        return resolve

    def _click_draft_row(self, page: Any, title: str, notes: list[str]) -> bool:
        if not title:
            return False
        try:
            locator = page.get_by_text(title, exact=False)
            count = locator.count()
        except Exception:
            return False
        for index in range(min(count, 10)):
            candidate = locator.nth(index)
            try:
                if not candidate.is_visible():
                    continue
            except Exception:
                continue
            try:
                candidate.click(timeout=5000)
            except Exception:
                continue
            notes.append("已点击草稿标题")
            page.wait_for_timeout(1500)
            with contextlib.suppress(Exception):
                page.wait_for_load_state("domcontentloaded", timeout=12000)
            page.wait_for_timeout(1200)
            return True
        return False

    def _cmd_fetch_draft(self, draft: dict[str, Any]) -> dict[str, Any]:
        if self._context is None and not self._read_session().get("logged_in"):
            raise LofterNotLoggedInError("老福特尚未登录，请先登录后再导入草稿。")
        self._ensure_context(headless=True)
        if not self._session_valid(self._login_page):
            self._write_session(False, {})
            raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再导入草稿。")
        notes: list[str] = []
        captures: list[dict[str, Any]] = []
        main_page = self._context.new_page()
        self._attach_capture(main_page, captures)
        detail_page = None
        try:
            target_page = main_page
            url = str(draft.get("url") or "")
            if self._is_detail_url(url):
                self._goto(main_page, url, notes)
            else:
                if self._drafts_page_url:
                    self._goto(main_page, self._drafts_page_url, notes)
                else:
                    self._goto_drafts_page(main_page, notes)
                if self._is_login_url(self._page_url(main_page)):
                    self._write_session(False, {})
                    raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再导入草稿。")
                main_page.wait_for_timeout(2200)
                pages_before = set(self._context.pages)
                title = str(draft.get("title") or "").strip()
                if not self._click_draft_row(main_page, title, notes):
                    raise LofterError(
                        "无法在草稿箱中定位这篇草稿（标题可能为空或已改名）。"
                        "请刷新草稿箱后重试，并把诊断目录里的 latest.json 反馈给开发者。"
                    )
                fresh_pages = [item for item in self._context.pages if item not in pages_before]
                if fresh_pages:
                    detail_page = fresh_pages[0]
                    target_page = detail_page
                    self._attach_capture(detail_page, captures)
                    with contextlib.suppress(Exception):
                        detail_page.wait_for_load_state("domcontentloaded", timeout=15000)
            if self._is_login_url(self._page_url(target_page)):
                self._write_session(False, {})
                raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再导入草稿。")
            target_page.wait_for_timeout(2200)
            chosen = self._extract_best_content(target_page, captures, str(draft.get("id") or ""))
            if chosen is None:
                target_page.wait_for_timeout(2000)
                chosen = self._extract_best_content(
                    target_page, captures, str(draft.get("id") or "")
                )
            page_info = {
                "url": self._page_url(target_page),
                "title": self._safe_title(target_page),
                "text": self._body_text(target_page, 600),
            }
            if chosen is None:
                self._write_diagnostics(
                    "fetch_draft",
                    pages=[page_info],
                    captures=captures,
                    notes=[*notes, "未找到正文"],
                )
                raise LofterError(
                    "没有在该草稿页面中找到正文内容。老福特可能已改版，或该草稿需要"
                    "二次验证/尚未保存。请查看诊断目录里的 latest.json 并反馈给开发者。"
                )
            image_notes: list[str] = []
            resolver = self._make_image_resolver(self._page_url(target_page), image_notes)
            raw = str(chosen.get("content") or "")
            content = html_to_storyloom(raw, resolve_image=resolver)
            if not content.strip():
                raise LofterError(
                    "找到的草稿正文转换后为空，已停止导入。请把诊断信息反馈给开发者。"
                )
            title = str(draft.get("title") or "").strip()
            if not title:
                try:
                    title = str(target_page.evaluate(_PAGE_TITLE_INPUT_JS) or "").strip()
                except Exception:
                    title = ""
            if not title:
                title = f"老福特草稿 {draft.get('id')}"
            remote_images = len(re.findall(r"!\[[^\]]*\]\(https?://", content))
            warnings: list[str] = []
            if chosen.get("digest_only"):
                warnings.append(
                    "只提取到摘要字段（digest/summary），正文可能不完整，请到老福特核对。"
                )
            if remote_images:
                warnings.append(
                    f"{remote_images} 张图片未能下载到本地，已保留远程 URL；"
                    "StoryLoom 编辑器可能无法直接预览这些图片。"
                )
            warnings.extend(image_notes)
            result = {
                "id": str(draft.get("id") or ""),
                "title": title,
                "kind": str(draft.get("kind") or "draft"),
                "url": self._page_url(target_page) or url,
                "updated_at": str(draft.get("updated_at") or ""),
                "content": content,
                "source": chosen.get("source") or "unknown",
                "html_length": len(raw),
                "digest_only": bool(chosen.get("digest_only")),
                "warnings": warnings,
                "fetched_at": utcnow(),
            }
            self._write_diagnostics(
                "fetch_draft",
                pages=[page_info],
                captures=captures,
                notes=[*notes, f"source={result['source']}", f"html_length={len(raw)}"],
                extra={"id": result["id"], "source": result["source"], "chars": len(content)},
            )
            return result
        finally:
            target_pages = [main_page]
            if detail_page is not None and detail_page is not main_page:
                target_pages.append(detail_page)
            for page in target_pages:
                try:
                    if not page.is_closed():
                        page.close()
                except Exception:
                    pass

    # -- import -------------------------------------------------------------
    def _fetch_link(self, database: Database, remote_id: str) -> dict[str, Any] | None:
        return database.fetch_one(
            "SELECT * FROM platform_links WHERE platform = 'lofter' AND remote_id = ?",
            (remote_id,),
        )

    def _upsert_link(
        self,
        database: Database,
        *,
        remote_id: str,
        remote_type: str,
        article_id: int | None,
        remote_title: str,
        remote_updated_at: str,
        url: str,
        content_hash: str,
    ) -> None:
        now = utcnow()
        database.execute(
            "INSERT INTO platform_links(platform, remote_id, remote_type, article_id, "
            "remote_title, remote_updated_at, url, last_imported_at, content_hash, "
            "created_at, updated_at) VALUES ('lofter', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(platform, remote_id) DO UPDATE SET "
            "remote_type = excluded.remote_type, article_id = excluded.article_id, "
            "remote_title = excluded.remote_title, remote_updated_at = excluded.remote_updated_at, "
            "url = excluded.url, last_imported_at = excluded.last_imported_at, "
            "content_hash = excluded.content_hash, updated_at = excluded.updated_at",
            (
                remote_id,
                remote_type,
                article_id,
                remote_title,
                remote_updated_at,
                url,
                now,
                content_hash,
                now,
                now,
            ),
        )

    @staticmethod
    def _content_hash(title: str, content: str) -> str:
        return hashlib.sha256(f"{title}\n\x00\n{content}".encode()).hexdigest()

    def _cmd_import_drafts(
        self,
        references: list[dict[str, Any]],
        article_service: ArticleService,
        database: Database,
        progress: Callable[[int, int, dict[str, Any]], None] | None,
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        total = len(references)

        def report(index: int, item: dict[str, Any]) -> None:
            if progress is None:
                return
            with contextlib.suppress(Exception):
                progress(index, total, item)

        for index, reference in enumerate(references, start=1):
            remote_id = str(reference.get("id") or "")
            result: dict[str, Any] = {
                "remote_id": remote_id,
                "title": str(reference.get("title") or ""),
                "status": "failed",
                "article_id": None,
                "error": "",
            }
            try:
                if reference.get("_missing"):
                    raise LofterError("所选草稿已不在缓存中，请刷新草稿箱后重试。")
                fetched = self._cmd_fetch_draft(reference)
                title = str(fetched.get("title") or "").strip() or f"老福特草稿 {remote_id}"
                content = str(fetched.get("content") or "")
                result["title"] = title
                content_hash = self._content_hash(title, content)
                existing = self._fetch_link(database, remote_id)
                article_id: int | None = None
                status = "imported"
                if existing is not None:
                    existing_article_id = existing.get("article_id")
                    current_article = (
                        article_service.get(int(existing_article_id))
                        if existing_article_id is not None
                        else None
                    )
                    if current_article is not None:
                        article_id = int(existing_article_id)
                        if str(existing.get("content_hash") or "") == content_hash:
                            result.update(
                                {"status": "skipped", "article_id": article_id, "error": ""}
                            )
                            results.append(result)
                            report(index, result)
                            continue
                        article_service.update(article_id, title, content)
                        status = "updated"
                    else:
                        created = article_service.create(title, content, fmt="markdown")
                        article_id = int(created["id"])
                        status = "imported"
                else:
                    created = article_service.create(title, content, fmt="markdown")
                    article_id = int(created["id"])
                    status = "imported"
                self._upsert_link(
                    database,
                    remote_id=remote_id,
                    remote_type=str(fetched.get("kind") or reference.get("kind") or "draft"),
                    article_id=article_id,
                    remote_title=title,
                    remote_updated_at=str(fetched.get("updated_at") or ""),
                    url=str(fetched.get("url") or reference.get("url") or ""),
                    content_hash=content_hash,
                )
                result.update({"status": status, "article_id": article_id, "error": ""})
            except Exception as exc:
                result.update(
                    {
                        "status": "failed",
                        "article_id": result.get("article_id"),
                        "error": str(exc)[:300] or type(exc).__name__,
                    }
                )
            results.append(result)
            report(index, result)
        summary = {
            "total": len(results),
            "imported": sum(1 for item in results if item["status"] == "imported"),
            "updated": sum(1 for item in results if item["status"] == "updated"),
            "skipped": sum(1 for item in results if item["status"] == "skipped"),
            "failed": sum(1 for item in results if item["status"] == "failed"),
        }
        self._write_diagnostics("import_drafts", extra=summary)
        return results

    # -- publish ------------------------------------------------------------
    @staticmethod
    def _base_publish_result(payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "ok": False,
            "mode": payload.get("mode"),
            "status": "failed",
            "verified": False,
            "filled": False,
            "title": payload.get("title") or "",
            "tags": list(payload.get("tags") or []),
            "warnings": list(payload.get("warnings") or []),
            "error": "",
            "message": "",
            "url": "",
            "article_id": payload.get("article_id"),
            "chapter_id": payload.get("chapter_id"),
        }

    def _close_publish_page(self) -> None:
        page = self._publish_page
        self._publish_page = None
        if page is not None:
            try:
                if not page.is_closed():
                    page.close()
            except Exception:
                pass

    def _ensure_text_modal(self, page: Any, notes: list[str]) -> Any:
        iframe = self._wait_for_editor_iframe(page, timeout_ms=7000)
        if iframe is not None:
            return iframe
        for selector in ("a.publishlink.n21", 'a[href="#publish=text"]'):
            try:
                locator = page.locator(selector)
                if locator.count() > 0 and locator.first.is_visible():
                    locator.first.click(timeout=4000)
                    notes.append(f"点击文字发布入口：{selector}")
                    page.wait_for_timeout(2500)
                    break
            except Exception:
                continue
        iframe = self._wait_for_editor_iframe(page, timeout_ms=5000)
        if iframe is not None:
            return iframe
        try:
            page.evaluate("() => { window.location.hash = '#publish=text'; }")
            notes.append("尝试通过 #publish=text 打开文字弹窗")
        except Exception:
            pass
        page.wait_for_timeout(2500)
        iframe = self._wait_for_editor_iframe(page, timeout_ms=5000)
        if iframe is not None:
            return iframe
        try:
            locator = page.get_by_text("文字", exact=True)
            for index in range(min(locator.count(), 4)):
                candidate = locator.nth(index)
                if candidate.is_visible():
                    candidate.click(timeout=4000)
                    notes.append("点击「文字」入口")
                    page.wait_for_timeout(2500)
                    break
        except Exception:
            pass
        return self._wait_for_editor_iframe(page, timeout_ms=6000)

    def _fill_title(self, page: Any, title: str) -> None:
        locator = page.locator('input[placeholder*="标题"]:visible')
        target = None
        try:
            count = locator.count()
        except Exception:
            count = 0
        for index in range(min(count, 5)):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible():
                    target = candidate
                    break
            except Exception:
                continue
        if target is None:
            raise LofterError(
                "未找到可见的标题输入框（老福特文字弹窗可能已改版）。"
                "页面仍保持打开，可手动填写后发布。"
            )
        target.click(timeout=5000)
        target.fill(title)
        page.wait_for_timeout(200)
        if target.input_value().strip() != title:
            try:
                handle = target.element_handle()
                page.evaluate(
                    """(args) => {
                        const el = args.el;
                        const proto = HTMLInputElement.prototype;
                        const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
                        setter.call(el, args.value);
                        el.dispatchEvent(new Event('input', { bubbles: true }));
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }""",
                    {"el": handle, "value": title},
                )
                page.wait_for_timeout(200)
            except Exception:
                pass
        if target.input_value().strip() != title:
            raise LofterError("标题自动填写后校验不一致，已停止，请在浏览器中手动填写标题。")

    def _fill_editor(self, frame: Any, html: str, page: Any) -> None:
        expected = _expected_text(html)
        try:
            frame.evaluate(_SET_EDITOR_HTML_JS, {"html": html})
        except Exception as exc:
            raise LofterError(
                f"无法写入老福特编辑器 iframe（{type(exc).__name__}）。"
                "页面仍保持打开，可手动粘贴正文。"
            ) from exc
        page.wait_for_timeout(400)
        try:
            text = str(frame.evaluate(_READ_EDITOR_JS) or "")
        except Exception:
            text = ""
        if expected and expected not in re.sub(r"\s+", "", text):
            try:
                frame.evaluate(_SET_EDITOR_INNERHTML_JS, {"html": html})
                page.wait_for_timeout(400)
                text = str(frame.evaluate(_READ_EDITOR_JS) or "")
            except Exception:
                text = ""
        if expected and expected not in re.sub(r"\s+", "", text):
            raise LofterError(
                "正文自动写入后校验失败：编辑器没有接受内容（老福特可能已改版）。"
                "页面仍保持打开，可手动粘贴正文后发布。"
            )

    def _fill_tags(self, page: Any, tags: list[str], warnings: list[str]) -> list[str]:
        if not tags:
            return []
        locator = page.locator('input[placeholder*="标签"]:visible')
        tag_input = None
        try:
            count = locator.count()
        except Exception:
            count = 0
        for index in range(min(count, 5)):
            candidate = locator.nth(index)
            try:
                if candidate.is_visible():
                    tag_input = candidate
                    break
            except Exception:
                continue
        if tag_input is None:
            warnings.append("未找到标签输入框，以下标签需要手动添加：" + "、".join(tags))
            return []
        filled: list[str] = []
        for tag in tags:
            try:
                tag_input.click(timeout=4000)
                tag_input.fill(tag)
                page.wait_for_timeout(150)
                tag_input.press("Enter")
                page.wait_for_timeout(220)
                remaining = tag_input.input_value().strip()
                if remaining:
                    tag_input.press(",")
                    page.wait_for_timeout(200)
                    remaining = tag_input.input_value().strip()
                if remaining:
                    with contextlib.suppress(Exception):
                        tag_input.fill("")
                    warnings.append(
                        f"标签「{tag}」未能自动录入（可能已达老福特标签上限或页面改版），"
                        "请手动添加剩余标签：" + "、".join(tags[len(filled) :])
                    )
                    break
                filled.append(tag)
            except Exception:
                warnings.append(
                    f"标签「{tag}」自动填写出错，请手动添加剩余标签："
                    + "、".join(tags[len(filled) :])
                )
                break
        return filled

    @staticmethod
    def _click_target(page: Any, target: str) -> bool:
        locator = page.locator(f'[data-sl-target="{target}"]')
        try:
            if locator.count() > 0 and locator.first.is_visible():
                locator.first.click(timeout=6000)
                return True
        except Exception:
            pass
        try:
            return bool(
                page.evaluate(
                    """(target) => {
                        const el = document.querySelector('[data-sl-target="' + target + '"]');
                        if (!el) return false;
                        el.click();
                        return true;
                    }""",
                    target,
                )
            )
        except Exception:
            return False

    def _network_outcome(
        self, captures: list[dict[str, Any]], start_index: int
    ) -> tuple[str | None, str]:
        for capture in captures[start_index:]:
            if str(capture.get("method") or "").upper() != "POST":
                continue
            url = str(capture.get("url") or "")
            if not _MUTATION_URL_RE.search(url):
                continue
            if re.search(r"loginCheck|login\.do|register", url, re.I):
                continue
            data = capture.get("json")
            if not isinstance(data, dict):
                continue
            status: Any = None
            message = ""
            for key in ("meta", "response"):
                block = data.get(key)
                if isinstance(block, dict) and "status" in block:
                    status = block.get("status")
                    message = str(block.get("msg") or block.get("message") or "")
                    break
            if status is None:
                for key in ("status", "code", "result"):
                    if key in data and isinstance(data[key], (int, str)):
                        status = data[key]
                        message = str(data.get("msg") or data.get("message") or "")
                        break
            if status is None:
                continue
            text = str(status)
            if text in {"200", "0", "201", "204"}:
                return "success", url
            if text.lstrip("-").isdigit():
                return "error", message or f"状态码 {text}"
        return None, ""

    def _new_failure_text(self, body: str, before: str) -> str:
        for match in _FAILURE_TEXT_RE.finditer(body):
            if match.group(0) not in before:
                start = max(0, match.start() - 40)
                end = min(len(body), match.end() + 90)
                return " ".join(body[start:end].split())
        return ""

    def _new_success_text(self, body: str, before: str) -> str:
        """Return a success phrase that was not already present before clicking."""
        for match in _SUCCESS_TEXT_RE.finditer(body):
            if match.group(0) not in before:
                return match.group(0)
        return ""

    def _wait_publish_signal(
        self,
        page: Any,
        captures: list[dict[str, Any]],
        start_index: int,
        *,
        before_url: str,
        before_text: str,
        timeout: float,
    ) -> dict[str, Any]:
        deadline = time.time() + timeout
        modal_closed = False
        while time.time() < deadline and not self._closing.is_set():
            try:
                page.wait_for_timeout(500)
            except Exception:
                time.sleep(0.5)
            outcome, detail = self._network_outcome(captures, start_index)
            if outcome == "success":
                return {
                    "verified": True,
                    "failed": False,
                    "signal": "network",
                    "url": self._page_url(page),
                    "error": "",
                }
            if outcome == "error":
                return {
                    "verified": False,
                    "failed": True,
                    "signal": "network-error",
                    "url": self._page_url(page),
                    "error": detail,
                }
            current_url = self._page_url(page)
            body = self._body_text(page)
            if self._new_success_text(body, before_text):
                return {
                    "verified": True,
                    "failed": False,
                    "signal": "toast",
                    "url": current_url,
                    "error": "",
                }
            failure = self._new_failure_text(body, before_text)
            if failure:
                return {
                    "verified": False,
                    "failed": True,
                    "signal": "toast-error",
                    "url": current_url,
                    "error": failure,
                }
            if current_url != before_url and ("/post/" in current_url or "/blog/" in current_url):
                return {
                    "verified": True,
                    "failed": False,
                    "signal": "url",
                    "url": current_url,
                    "error": "",
                }
            if self._find_editor_iframe(page) is None:
                modal_closed = True
        if modal_closed:
            return {
                "verified": False,
                "failed": False,
                "signal": "modal-closed",
                "url": self._page_url(page),
                "error": "编辑器已关闭，但没有捕获到明确的成功提示，无法确认是否成功。",
            }
        return {
            "verified": False,
            "failed": False,
            "signal": "timeout",
            "url": self._page_url(page),
            "error": "等待成功提示超时，无法确认是否成功。",
        }

    def _cmd_publish(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self._context is None and not self._read_session().get("logged_in"):
            raise LofterNotLoggedInError("老福特尚未登录。请先点击「登录老福特」完成登录，再发布。")
        self._ensure_context(headless=False)
        if self._login_check_request() is None and not self._session_cookies():
            self._write_session(False, {})
            raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再发布。")
        self._close_publish_page()
        page = self._context.new_page()
        self._publish_page = page
        captures: list[dict[str, Any]] = []
        self._attach_capture(page, captures)
        notes: list[str] = []
        base = self._base_publish_result(payload)
        mode = str(payload.get("mode") or "assist")
        try:
            self._goto(page, LOFTER_PUBLISH_TEXT_URL, notes)
            if self._is_login_url(self._page_url(page)):
                self._write_session(False, {})
                raise LofterNotLoggedInError("老福特登录状态已失效，请重新登录后再发布。")
            page.wait_for_timeout(3000)
            iframe = self._ensure_text_modal(page, notes)
            if iframe is None:
                raise LofterError(
                    "未能打开老福特「文字」发文弹窗（未找到编辑器 iframe）。"
                    "页面仍保持打开，可手动打开发文弹窗后再试。"
                )
            warnings = list(payload["warnings"])
            self._fill_title(page, str(payload["title"]))
            try:
                frame = iframe.content_frame()
            except Exception:
                frame = None
            if frame is None:
                raise LofterError("无法访问「文字」编辑器 iframe 的内容，请手动粘贴正文。")
            self._fill_editor(frame, str(payload["html"]), page)
            filled_tags = self._fill_tags(page, list(payload["tags"]), warnings)
            page.wait_for_timeout(400)
            base.update(
                {
                    "filled": True,
                    "warnings": warnings,
                    "title": str(payload["title"]),
                    "tags": list(payload["tags"]),
                    "tags_filled": filled_tags,
                    "url": self._page_url(page),
                }
            )
            if mode == "assist":
                base.update(
                    {
                        "ok": True,
                        "status": "filled",
                        "verified": True,
                        "message": "已预填标题、正文"
                        + ("和标签" if filled_tags else "")
                        + "。请在浏览器里检查内容并点击发布，软件不会替你点击发布。",
                    }
                )
                self._write_diagnostics(
                    "publish",
                    pages=[self._diagnostic_page(page, 500)],
                    captures=captures,
                    notes=[*notes, "mode=assist", "status=filled"],
                )
                return base

            buttons = page.evaluate(_MARK_BUTTONS_JS)
            if not isinstance(buttons, dict) or not buttons.get("ok"):
                base.update(
                    {
                        "ok": False,
                        "status": "failed",
                        "error": "内容已预填，但无法定位发文弹窗根节点来查找按钮。"
                        "内容仍在浏览器编辑器中，请手动保存/发布。",
                    }
                )
                return base
            target = "draft" if mode == "draft" else "publish"
            if not buttons.get(target):
                label = "存为草稿" if target == "draft" else "发布"
                base.update(
                    {
                        "ok": False,
                        "status": "failed",
                        "error": f"已预填内容，但没有找到可见的「{label}」按钮"
                        "（老福特可能已改版）。"
                        "内容仍在浏览器编辑器中，请手动点击该按钮。",
                    }
                )
                return base
            before_text = self._body_text(page)
            before_url = self._page_url(page)
            start_index = len(captures)
            if not self._click_target(page, target):
                base.update(
                    {
                        "ok": False,
                        "status": "failed",
                        "error": f"已找到「{target}」按钮但点击失败，请在浏览器中手动点击。",
                    }
                )
                return base
            notes.append(f"点击按钮：{target}")
            page.wait_for_timeout(900)
            if target == "publish":
                for _attempt in range(3):
                    if self._find_editor_iframe(page) is None:
                        break
                    if self._new_success_text(self._body_text(page), before_text):
                        break
                    try:
                        confirm = page.evaluate(_MARK_CONFIRM_JS)
                    except Exception:
                        confirm = None
                    if isinstance(confirm, dict) and confirm.get("found"):
                        if self._click_target(page, "confirm"):
                            notes.append("点击发布确认框：" + str(confirm.get("text") or ""))
                            page.wait_for_timeout(800)
                        break
                    page.wait_for_timeout(600)
            signal = self._wait_publish_signal(
                page,
                captures,
                start_index,
                before_url=before_url,
                before_text=before_text,
                timeout=10.0 if target == "draft" else 20.0,
            )
            result_url = str(signal.get("url") or self._page_url(page))
            if signal.get("verified"):
                success_word = "发布成功" if target == "publish" else "已存为草稿"
                base.update(
                    {
                        "ok": True,
                        "status": "published" if target == "publish" else "draft_saved",
                        "verified": True,
                        "message": f"{success_word}（检测信号：{signal.get('signal')}）。",
                        "url": result_url,
                    }
                )
            elif signal.get("failed"):
                base.update(
                    {
                        "ok": False,
                        "status": "failed",
                        "verified": False,
                        "error": "老福特拒绝了本次操作：" + str(signal.get("error") or "未知原因"),
                        "url": result_url,
                    }
                )
            else:
                base.update(
                    {
                        "ok": False,
                        "status": "submitted_unverified",
                        "verified": False,
                        "error": str(signal.get("error") or "无法确认操作结果。")
                        + " 页面仍保持打开，请到老福特网页端确认，并查看诊断信息。",
                        "url": result_url,
                    }
                )
            self._write_diagnostics(
                "publish",
                pages=[self._diagnostic_page(page, 600)],
                captures=captures,
                notes=[
                    *notes,
                    f"mode={mode}",
                    f"status={base['status']}",
                    f"signal={signal.get('signal')}",
                ],
                extra={
                    "title": base["title"],
                    "status": base["status"],
                    "verified": base["verified"],
                },
            )
            return base
        except LofterError:
            with contextlib.suppress(Exception):
                self._write_diagnostics(
                    "publish",
                    pages=[self._diagnostic_page(page, 400)],
                    captures=captures,
                    notes=[*notes, "aborted"],
                )
            raise


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _login_check_available(context: Any) -> bool:
    """Whether the loginCheck request itself failed (network) rather than saying "out"."""
    if context is None:
        return False
    try:
        response = context.request.get(LOGIN_CHECK_URL, timeout=10000)
        payload = response.json()
    except Exception:
        return False
    return isinstance(payload, dict) and isinstance(payload.get("meta"), dict)
