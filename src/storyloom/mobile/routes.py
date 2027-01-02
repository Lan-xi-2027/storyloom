# ruff: noqa: RUF001
"""Mobile-only API endpoints mounted under ``/api/mobile``.

Everything else the phone needs is served by the existing routes (articles,
characters, promptlab, writing, agent, settings).  This module adds only what
the desktop app cannot offer through those routes:

* ``ping`` / ``info`` / ``library`` / ``media`` (inline article images);
* ``outfit`` — AI costume setting through the desktop runtime;
* ``llm`` — safe LLM-only settings save/test/model list;
* ``lofter/*`` — thin adapter over ``runtime.lofter`` (the desktop's
  ``LofterService``; the phone only triggers, the computer's browser does the work).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import os
import shutil
import threading
import uuid
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from storyloom import __version__
from storyloom.config import LLM_PRESETS, StoryConfig
from storyloom.providers.errors import ProviderFailure
from storyloom.providers.llm.catalog import preset_entries
from storyloom.providers.llm.registry import create_llm
from storyloom.services.articles import ArticleService
from storyloom.services.characters import CharacterService
from storyloom.services.outfit import (
    OUTFIT_FIELD_LIMIT,
    OUTFIT_HINT_CHARS,
    OUTFIT_MAX_IMAGE_BYTES,
    OUTFIT_MAX_IMAGES,
)
from storyloom.services.richtext import (
    ALLOWED_IMAGE_SUFFIXES,
    ARTICLE_IMAGE_FOLDER,
    article_image_path,
)

from .constants import MOBILE_NAME, MOBILE_TMP_DIR

router = APIRouter(prefix="/api/mobile", tags=["mobile"])

_ALLOWED_LLM_PROVIDERS = ("openai_compatible", "anthropic", "demo")
_SNIFF_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
_LLM_KEY_LOCK = threading.Lock()
_LOGIN_LOCK = threading.Lock()
_LOFTER_ERROR_NAMES = frozenset(
    {"LofterError", "LofterUnavailableError", "LofterNotLoggedInError", "LofterLoginTimeout"}
)
_FAILURE_TEXT = {
    "auth": "认证失败，请检查 API Key 是否正确。",
    "timeout": "连接超时，请检查网络或 Base URL。",
    "connection": "无法连接到服务商，请检查 Base URL 和网络。",
    "not_found": "服务商没有提供该接口（404），请检查 Base URL 或模型列表接口。",
    "rate_limit": "请求被服务商限流，请稍后重试。",
    "response": "服务商返回了无法解析的响应。",
}


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _notify(request: Request, domain: str) -> None:
    callback = getattr(request.app.state, "notify", None)
    if callable(callback):
        with contextlib.suppress(Exception):
            callback(str(domain))


# ---------------------------------------------------------------------------
# Ping / info / library / media
# ---------------------------------------------------------------------------
@router.get("/ping")
def ping() -> dict:
    return {"ok": True, "name": MOBILE_NAME, "version": __version__}


@router.get("/info")
def info(request: Request) -> dict:
    config: StoryConfig = request.app.state.config
    runtime = request.app.state.runtime
    llm = config.llm
    lofter = getattr(runtime, "lofter", None)
    return {
        "name": MOBILE_NAME,
        "version": __version__,
        "mobile": True,
        "demo": bool(config.app.demo_mode),
        "provider": llm.provider,
        "model": llm.model,
        "preset": llm.preset,
        "llm": {
            "provider": llm.provider,
            "model": llm.model,
            "preset": llm.preset,
            "base_url": llm.base_url,
            "demo": llm.provider == "demo",
        },
        "features": {
            "images": False,
            "localgen": False,
            "mobile": True,
            "outfit": True,
            "promptlab": True,
            "lofter": lofter is not None,
        },
    }


@router.get("/library")
def library(request: Request, q: str = "") -> dict:
    """Articles with their chapter rows (chapter count) for the phone library list."""
    service = ArticleService(request.app.state.database)
    return {"items": service.list_tree(q[:200])}


@router.get("/media")
def media(request: Request, path: str = "") -> FileResponse:
    """Serve an inline article image (``images/articles/...``) to the paired phone."""
    relative = (path or "").strip().replace("\\", "/")
    if not relative.startswith(f"{ARTICLE_IMAGE_FOLDER}/"):
        raise HTTPException(status_code=404, detail="Image not found.")
    candidate = PurePosixPath(relative)
    if ".." in candidate.parts or candidate.suffix.lower() not in ALLOWED_IMAGE_SUFFIXES:
        raise HTTPException(status_code=404, detail="Image not found.")
    resolved = article_image_path(Path(request.app.state.config.data_dir), relative)
    if resolved is None:
        raise HTTPException(status_code=404, detail="Image not found.")
    return FileResponse(resolved)


# ---------------------------------------------------------------------------
# AI outfit setting
# ---------------------------------------------------------------------------
class OutfitImage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="image", max_length=200)
    data_base64: str = Field(default="", max_length=32_000_000)


class OutfitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    character_id: int | None = None
    character: dict[str, Any] | None = None
    images: list[OutfitImage] = Field(default_factory=list)
    use_web: bool = True
    hint: str = Field(default="", max_length=OUTFIT_HINT_CHARS * 2)


def _sniff_suffix(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[:2] == b"BM":
        return ".bmp"
    return None


def _image_suffix(name: str, data: bytes) -> str | None:
    suffix = Path(name or "").suffix.lower()
    if suffix in _SNIFF_SUFFIXES:
        return suffix
    return _sniff_suffix(data)


@router.post("/outfit")
def outfit(payload: OutfitInput, request: Request) -> dict:
    """Generate one character's costume setting (reference images, optional web research)."""
    runtime = request.app.state.runtime
    generator = getattr(runtime, "generate_outfit", None)
    if not callable(generator):
        raise HTTPException(status_code=503, detail="AI 服装设定在当前运行环境不可用。")
    if payload.character_id is not None and payload.character is not None:
        raise HTTPException(status_code=422, detail="请只提供 character_id 或 character 其中之一。")
    if payload.character_id is not None:
        character = CharacterService(request.app.state.database).get(payload.character_id)
        if not character:
            raise HTTPException(status_code=404, detail="Character not found.")
    elif payload.character:
        character = dict(payload.character)
    else:
        raise HTTPException(status_code=422, detail="请提供角色档案（character_id 或 character）。")
    name = str(character.get("name") or "").strip()
    if not name:
        raise HTTPException(status_code=422, detail="生成服装设定前需要先填写角色名。")
    if len(payload.images) > OUTFIT_MAX_IMAGES:
        raise HTTPException(status_code=422, detail=f"参考图最多 {OUTFIT_MAX_IMAGES} 张。")
    hint = (payload.hint or "").strip()[:OUTFIT_HINT_CHARS]
    limit_mb = OUTFIT_MAX_IMAGE_BYTES // (1024 * 1024)
    data_dir = Path(request.app.state.config.data_dir)
    tmp_root = data_dir / MOBILE_TMP_DIR / "outfit"
    tmp_dir = tmp_root / uuid.uuid4().hex
    paths: list[str] = []
    try:
        for index, image in enumerate(payload.images, start=1):
            raw = (image.data_base64 or "").strip()
            if raw.startswith("data:") and "," in raw:
                raw = raw.split(",", 1)[1]
            if not raw:
                raise HTTPException(status_code=422, detail=f"第 {index} 张参考图缺少图片数据。")
            if len(raw) > (OUTFIT_MAX_IMAGE_BYTES * 2):
                raise HTTPException(
                    status_code=413, detail=f"第 {index} 张参考图超过 {limit_mb} MB 限制。"
                )
            try:
                data = base64.b64decode(raw, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise HTTPException(
                    status_code=422, detail=f"第 {index} 张参考图不是有效的 base64 数据。"
                ) from exc
            if not data:
                raise HTTPException(status_code=422, detail=f"第 {index} 张参考图为空。")
            if len(data) > OUTFIT_MAX_IMAGE_BYTES:
                raise HTTPException(
                    status_code=413, detail=f"第 {index} 张参考图超过 {limit_mb} MB 限制。"
                )
            suffix = _image_suffix(image.name, data)
            if suffix is None:
                raise HTTPException(
                    status_code=415,
                    detail=f"第 {index} 张参考图类型不支持：仅支持 JPG、PNG、WebP、GIF、BMP。",
                )
            tmp_dir.mkdir(parents=True, exist_ok=True)
            target = tmp_dir / f"ref-{index}{suffix}"
            target.write_bytes(data)
            paths.append(str(target))
        try:
            result = generator(character, paths, use_web=bool(payload.use_web), hint=hint)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)[:800]) from exc
        except ProviderFailure:
            raise
        except OSError as exc:
            raise HTTPException(status_code=503, detail=f"AI 服装设定失败：{exc}") from exc
        if isinstance(result, dict):
            return result
        return {"outfit": str(result or ""), "uncertainties": []}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        for directory in (tmp_dir, tmp_root, tmp_root.parent):
            with contextlib.suppress(OSError):
                directory.rmdir()


# ---------------------------------------------------------------------------
# LLM settings (safe subset: no image settings, no API key is ever returned)
# ---------------------------------------------------------------------------
class LLMSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(default="openai_compatible", max_length=40)
    preset: str = Field(default="custom", max_length=40)
    base_url: str = Field(default="", max_length=500)
    chat_path: str = Field(default="", max_length=300)
    model: str = Field(default="", max_length=200)
    api_key: str | None = Field(default=None, max_length=8192)


def _key_configured(runtime: Any, env_name: str) -> bool:
    if os.environ.get(env_name, "").strip():
        return True
    checker = getattr(runtime, "has_stored_key", None)
    if callable(checker):
        with contextlib.suppress(Exception):
            return bool(checker())
    return False


def _llm_public(runtime: Any) -> dict[str, Any]:
    config: StoryConfig = runtime.config
    llm = config.llm
    configured = _key_configured(runtime, llm.api_key_env)
    return {
        "provider": llm.provider,
        "preset": llm.preset,
        "base_url": llm.base_url,
        "chat_path": llm.chat_path,
        "model": llm.model,
        "api_key_env": llm.api_key_env,
        "api_key_configured": configured,
        "api_key_hint": "••••••••" if configured else "",
        "resolved_base_url": llm.resolved_base_url,
        "resolved_chat_path": llm.resolved_chat_path,
        "demo": bool(config.app.demo_mode),
    }


def _readable_validation(exc: ValidationError) -> str:
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()) if part != "__root__")
        message = str(error.get("msg") or "invalid value")
        return f"{location}: {message}" if location else message
    return "配置校验失败。"


def _candidate_config(runtime: Any, payload: LLMSettingsInput) -> StoryConfig:
    """Validate an LLM-only change against a copy of the live configuration."""
    current: StoryConfig = runtime.config
    provider = (payload.provider or "").strip()
    if provider not in _ALLOWED_LLM_PROVIDERS:
        raise ValueError(f"provider 只能是 {' / '.join(_ALLOWED_LLM_PROVIDERS)} 之一。")
    preset = (payload.preset or "custom").strip()
    if preset not in LLM_PRESETS:
        raise ValueError(f"未知的服务商预设：{preset}。")
    raw = current.model_dump(exclude={"source_path", "configured"})
    llm = dict(raw.get("llm") or {})
    llm.update(
        {
            "provider": provider,
            "preset": "custom" if provider == "demo" else preset,
            "base_url": (payload.base_url or "").strip(),
            "chat_path": (payload.chat_path or "").strip(),
            "model": (payload.model or "").strip(),
        }
    )
    raw["llm"] = llm
    raw["configured"] = True
    try:
        candidate = StoryConfig.model_validate(raw)
    except ValidationError as exc:
        raise ValueError(_readable_validation(exc)) from exc
    candidate.configured = True
    candidate.source_path = current.source_path
    # StoryConfig skips URL/model requirements in demo mode; the phone settings form
    # must still refuse an incomplete real provider (even while demo data is loaded).
    if provider != "demo":
        if not candidate.llm.model.strip():
            raise ValueError("llm.model: 请填写模型名（例如 deepseek-chat）。")
        if not candidate.llm.resolved_base_url:
            raise ValueError("llm.base_url: 请填写 Base URL 或选择服务商预设。")
    return candidate


def _describe_failure(kind: str, status: Any = None) -> str:
    if kind == "auth":
        if status:
            return f"认证失败（HTTP {status}），请检查 API Key 是否正确。"
        return _FAILURE_TEXT["auth"]
    if kind == "http":
        return f"服务商返回 HTTP {status}。" if status else "服务商返回了错误响应。"
    base = _FAILURE_TEXT.get(kind)
    if base is None:
        return f"连接失败（{kind}{' HTTP ' + str(status) if status else ''}）。"
    return base


@contextlib.contextmanager
def _temporary_key(llm: Any, api_key: str) -> Iterator[None]:
    """Temporarily expose an unsaved API key to the provider via the environment."""
    key = (api_key or "").strip()
    if not key:
        yield
        return
    name = llm.api_key_env
    with _LLM_KEY_LOCK:
        previous = os.environ.get(name)
        os.environ[name] = key
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous


@router.get("/llm")
def llm_info(request: Request) -> dict:
    runtime = request.app.state.runtime
    return {
        "llm": _llm_public(runtime),
        "presets": preset_entries(),
        "providers": list(_ALLOWED_LLM_PROVIDERS),
    }


@router.post("/llm")
def save_llm(payload: LLMSettingsInput, request: Request) -> dict:
    """Save LLM provider settings to config.toml and (optionally) the API key to SecretStore."""
    runtime = request.app.state.runtime
    try:
        candidate = _candidate_config(runtime, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    config: StoryConfig = runtime.config
    llm = config.llm
    llm.provider = candidate.llm.provider
    llm.preset = candidate.llm.preset
    llm.base_url = candidate.llm.base_url
    llm.chat_path = candidate.llm.chat_path
    llm.model = candidate.llm.model
    key = (payload.api_key or "").strip()
    saved_key = False
    key_error = ""
    if key:
        store = getattr(runtime, "store_api_key", None)
        try:
            if callable(store):
                store(key)
            else:
                os.environ[llm.api_key_env] = key
            saved_key = True
        except Exception as exc:  # SecretStoreError or OS errors
            key_error = str(exc)[:300]
    try:
        from storyloom.desktop.config import save_desktop_config

        save_desktop_config(config, config.source_path)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail=f"LLM 配置已应用到当前会话，但写入 config.toml 失败：{exc}",
        ) from exc
    if key_error:
        raise HTTPException(
            status_code=500,
            detail=f"配置已保存，但 API Key 写入凭据库失败：{key_error}",
        )
    return {
        "ok": True,
        "saved_key": saved_key,
        "restart_required": False,
        "llm": _llm_public(runtime),
    }


@router.post("/llm/test")
async def test_llm(payload: LLMSettingsInput, request: Request) -> dict:
    runtime = request.app.state.runtime
    try:
        candidate = _candidate_config(runtime, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    key = (payload.api_key or "").strip()
    try:
        with _temporary_key(candidate.llm, key):
            result = await create_llm(candidate.llm).health()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"连接测试失败：{str(exc)[:300]}") from exc
    if not isinstance(result, dict):
        result = {"ok": bool(result)}
    if not result.get("ok"):
        detail = _describe_failure(str(result.get("kind") or "connection"), result.get("status"))
        raise HTTPException(status_code=502, detail=detail)
    return {
        "ok": True,
        "provider": candidate.llm.provider,
        "model": candidate.llm.model,
        "health": result,
    }


@router.post("/llm/models")
async def list_models(payload: LLMSettingsInput, request: Request) -> dict:
    runtime = request.app.state.runtime
    try:
        candidate = _candidate_config(runtime, payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    key = (payload.api_key or "").strip()
    try:
        with _temporary_key(candidate.llm, key):
            models = await create_llm(candidate.llm).list_models()
    except ProviderFailure as exc:
        raise HTTPException(
            status_code=502, detail=_describe_failure(str(exc.kind), exc.status)
        ) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"拉取模型列表失败：{str(exc)[:300]}") from exc
    cleaned = sorted({str(model).strip() for model in models if str(model).strip()})
    return {"models": cleaned}


# ---------------------------------------------------------------------------
# LOFTER (老福特) adapter: thin passthrough to runtime.lofter
# ---------------------------------------------------------------------------
class LofterImportInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drafts: list[dict[str, Any] | str] | None = None
    ids: list[str] | None = None


class LofterPublishInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    article_id: int
    title: str | None = Field(default=None, max_length=1000)
    tags: str | list[str] | None = None
    mode: Literal["assist", "auto", "draft"] = "assist"
    kind: str = Field(default="text", max_length=20)
    chapter_id: int | None = None
    allow_image_placeholders: bool = False


_LOFTER_UNAVAILABLE = (
    "老福特功能在当前电脑端不可用：电脑端未启用老福特服务。"
    "请确认电脑端已安装 Playwright 与可用浏览器（Edge/Chrome），重启 StoryLoom 后再试。"
)


def _raise_lofter(exc: Exception) -> NoReturn:
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=422, detail=str(exc)[:800]) from exc
    name = type(exc).__name__
    if name in _LOFTER_ERROR_NAMES:
        detail = str(exc)[:600] or "老福特服务当前不可用。"
        raise HTTPException(status_code=503, detail=detail) from exc
    raise HTTPException(status_code=502, detail=f"老福特操作失败：{str(exc)[:400]}") from exc


def _lofter_service(request: Request) -> Any:
    runtime = request.app.state.runtime
    service = getattr(runtime, "lofter", None)
    if service is None:
        raise HTTPException(status_code=503, detail=_LOFTER_UNAVAILABLE)
    if getattr(service, "closed", False) is True:
        raise HTTPException(status_code=503, detail="老福特服务已关闭，请重启 StoryLoom 后再试。")
    return service


def _login_state(request: Request) -> dict[str, Any]:
    state = getattr(request.app.state, "lofter_login", None)
    if not isinstance(state, dict):
        return {"running": False, "ok": None, "error": "", "started_at": "", "logged_in": None}
    with _LOGIN_LOCK:
        data = dict(state)
    data.pop("result", None)
    return data


def _normalize_lofter_status(raw: Any) -> dict[str, Any]:
    data = dict(raw) if isinstance(raw, dict) else {}
    available = data.get("available")
    if available is None:
        available = bool(data.get("ok", True))
    logged_in = data.get("logged_in")
    if logged_in is None:
        logged_in = bool(data.get("loggedIn", False))
    account = data.get("account")
    if not isinstance(account, dict):
        account = {}
    account_name = str(
        account.get("nick_name")
        or account.get("blog_name")
        or account.get("name")
        or data.get("account_name")
        or ""
    )
    message = str(data.get("message") or data.get("reason") or data.get("detail") or "")
    data.update(
        {
            "available": bool(available),
            "logged_in": bool(logged_in),
            "account": account,
            "account_name": account_name,
            "browser_running": bool(data.get("browser_running", False)),
            "message": message,
            "reason": "" if bool(available) else message,
        }
    )
    return data


@router.get("/lofter/status")
def lofter_status(request: Request) -> dict:
    """Availability/login status.  Returns 200 with ``available: false`` when absent."""
    runtime = request.app.state.runtime
    service = getattr(runtime, "lofter", None)
    login_state = _login_state(request)
    if service is None:
        return {
            "available": False,
            "logged_in": False,
            "account": {},
            "account_name": "",
            "browser_running": False,
            "message": _LOFTER_UNAVAILABLE,
            "reason": _LOFTER_UNAVAILABLE,
            "login": login_state,
        }
    try:
        raw = service.status()
    except Exception as exc:
        message = f"读取老福特状态失败：{str(exc)[:300]}"
        return {
            "available": False,
            "logged_in": False,
            "account": {},
            "account_name": "",
            "browser_running": False,
            "message": message,
            "reason": message,
            "login": login_state,
        }
    data = _normalize_lofter_status(raw)
    data["login"] = login_state
    return data


@router.post("/lofter/login")
def lofter_login(request: Request) -> dict:
    """Ask the computer to open the LOFTER login page; the phone polls status."""
    service = _lofter_service(request)
    try:
        current = _normalize_lofter_status(service.status())
    except Exception:
        current = {"available": True}
    if not current.get("available", True):
        raise HTTPException(
            status_code=503, detail=str(current.get("message") or _LOFTER_UNAVAILABLE)
        )
    state = getattr(request.app.state, "lofter_login", None)
    if not isinstance(state, dict):
        state = {"running": False, "ok": None, "error": "", "logged_in": None, "started_at": ""}
        request.app.state.lofter_login = state
    with _LOGIN_LOCK:
        if state.get("running"):
            return {
                "ok": True,
                "opened": True,
                "pending": True,
                "running": True,
                "message": "电脑端浏览器登录页已经打开，请在电脑上完成登录后等待手机自动刷新状态。",
            }
        state.update(
            {
                "running": True,
                "ok": None,
                "error": "",
                "logged_in": None,
                "started_at": _utcnow_iso(),
            }
        )

    def worker() -> None:
        try:
            result = service.open_login()
        except Exception as exc:
            with _LOGIN_LOCK:
                state.update(
                    {"running": False, "ok": False, "error": str(exc)[:500] or type(exc).__name__}
                )
        else:
            logged = bool(result.get("logged_in")) if isinstance(result, dict) else False
            with _LOGIN_LOCK:
                state.update({"running": False, "ok": True, "logged_in": logged, "error": ""})

    threading.Thread(target=worker, name="storyloom-mobile-lofter-login", daemon=True).start()
    return {
        "ok": True,
        "opened": True,
        "pending": True,
        "running": True,
        "message": "已请求在电脑上打开老福特登录页，请在电脑浏览器里完成登录；"
        "手机端会自动检测登录状态。",
    }


@router.post("/lofter/logout")
def lofter_logout(request: Request) -> dict:
    service = _lofter_service(request)
    try:
        result = service.logout()
    except Exception as exc:
        _raise_lofter(exc)
    data = _normalize_lofter_status(result)
    data["ok"] = True
    data.setdefault("message", "已退出登录。")
    return data


@router.get("/lofter/drafts")
def lofter_drafts(request: Request) -> dict:
    service = _lofter_service(request)
    try:
        result = service.list_drafts()
    except Exception as exc:
        _raise_lofter(exc)
    if isinstance(result, dict):
        data = dict(result)
        items = data.get("items") or data.get("drafts") or []
    else:
        data = {}
        items = result or []
    items = [dict(item) for item in items if isinstance(item, dict)]

    def _updated(item: dict[str, Any]) -> str:
        return str(item.get("updated_at") or item.get("updated") or "")

    items.sort(key=_updated, reverse=True)
    return {**data, "items": items, "total": len(items)}


@router.post("/lofter/drafts/import")
def lofter_import(payload: LofterImportInput, request: Request) -> dict:
    service = _lofter_service(request)
    selected: list[Any] = list(payload.drafts) if payload.drafts else list(payload.ids or [])
    if not selected:
        raise HTTPException(status_code=422, detail="请选择要导入的草稿。")
    if len(selected) > 100:
        raise HTTPException(status_code=422, detail="一次最多导入 100 篇草稿。")
    article_service = ArticleService(request.app.state.database)
    try:
        result = service.import_drafts(selected, article_service)
    except Exception as exc:
        _raise_lofter(exc)
    items = [dict(item) for item in (result or []) if isinstance(item, dict)]
    summary = {
        "total": len(items),
        "imported": sum(1 for item in items if item.get("status") == "imported"),
        "updated": sum(1 for item in items if item.get("status") == "updated"),
        "skipped": sum(1 for item in items if item.get("status") == "skipped"),
        "failed": sum(1 for item in items if item.get("status") == "failed"),
    }
    if summary["imported"] or summary["updated"]:
        _notify(request, "articles")
    _notify(request, "lofter")
    return {"items": items, **summary}


@router.post("/lofter/publish")
def lofter_publish(payload: LofterPublishInput, request: Request) -> dict:
    service = _lofter_service(request)
    options: dict[str, Any] = {
        "mode": payload.mode,
        "kind": payload.kind,
        "allow_image_placeholders": bool(payload.allow_image_placeholders),
    }
    if payload.title is not None:
        options["title"] = payload.title
    if payload.tags is not None:
        options["tags"] = payload.tags
    if payload.chapter_id is not None:
        options["chapter_id"] = payload.chapter_id
    try:
        result = service.publish_article(int(payload.article_id), options)
    except Exception as exc:
        _raise_lofter(exc)
    if not isinstance(result, dict):
        result = {"ok": bool(result), "message": ""}
    data = dict(result)
    data.setdefault("ok", False)
    data.setdefault("status", "filled" if data.get("ok") else "failed")
    data.setdefault("warnings", [])
    data.setdefault("error", "")
    data.setdefault("message", "")
    if data.get("ok") or data.get("filled"):
        _notify(request, "lofter")
    return data


__all__ = ["OUTFIT_FIELD_LIMIT", "router"]
