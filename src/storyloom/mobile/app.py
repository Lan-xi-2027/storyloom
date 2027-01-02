# ruff: noqa: RUF001
"""FastAPI application for the mobile (LAN) client.

Design notes
------------
* No docs/openapi pages.
* Only private-network clients may call ``/api/*``; every API except
  ``GET /api/mobile/ping`` requires the pairing token (header
  ``X-StoryLoom-Token`` or ``token`` query parameter).
* Image generation routes and backup routes are **not mounted**; the prompt
  workshop is forced to ``create_image=False`` and the agent runs with
  ``MOBILE_DISABLED_TOOLS`` removed.
* The static mobile web app is served from ``/m/`` (``/`` and ``/m`` redirect
  there, keeping the query string so ``?token=...`` survives).
* Every successful write request notifies the desktop runtime through
  ``app.state.notify(domain)`` so its pages refresh.
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from storyloom import __version__
from storyloom.errors import AppError
from storyloom.i18n import negotiate, translate
from storyloom.providers.errors import ProviderFailure
from storyloom.security import SecurityError

from .auth import (
    ANONYMOUS_API_PATHS,
    domain_for_path,
    is_private_client,
    request_token,
    token_matches,
)
from .constants import (
    MOBILE_DISABLED_TOOLS,
    MOBILE_MAX_REQUEST_BYTES,
    MOBILE_NAME,
)
from .routes import router as mobile_router
from .service import MobileSyncService

STATIC_DIR = Path(__file__).with_name("static")
_MAX_BODY_BYTES = MOBILE_MAX_REQUEST_BYTES


def _expected_token(runtime: Any, service: MobileSyncService | None) -> str:
    if service is not None:
        return service.token
    sync = getattr(runtime, "mobile_sync", None)
    token = getattr(sync, "token", None)
    if isinstance(token, str) and token:
        return token
    # Standalone app (tests / embedding): reuse the persisted pairing state.
    return MobileSyncService(runtime, autostart=False).token


def create_mobile_app(runtime: Any, *, service: MobileSyncService | None = None) -> FastAPI:
    """Build the phone-facing FastAPI app over the live desktop runtime."""
    app = FastAPI(
        title=MOBILE_NAME,
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = runtime.config
    app.state.database = runtime.database
    app.state.runtime = runtime
    app.state.mobile = True
    app.state.desktop = False
    app.state.disabled_tools = MOBILE_DISABLED_TOOLS
    app.state.allow_image_generation = False
    app.state.service = service
    app.state.token = _expected_token(runtime, service)
    app.state.lofter_login = {
        "running": False,
        "ok": None,
        "error": "",
        "logged_in": None,
        "started_at": "",
    }

    def runtime_notify(domain: str) -> None:
        target = service if service is not None else getattr(runtime, "mobile_sync", None)
        if target is not None and hasattr(target, "notify_change"):
            with contextlib.suppress(Exception):
                target.notify_change(domain)
            return
        callback = getattr(runtime, "notify_mobile_change", None)
        if callable(callback):
            with contextlib.suppress(Exception):
                callback(domain)

    app.state.notify = runtime_notify

    @app.middleware("http")
    async def mobile_guard(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        client = request.client.host if request.client else ""
        if path.startswith("/api/"):
            if not is_private_client(client):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "仅允许同一局域网或本机的设备访问手机版接口。"},
                )
            if path not in ANONYMOUS_API_PATHS:
                active = app.state.service
                expected = active.token if active is not None else app.state.token
                if not token_matches(expected, request_token(request)):
                    return JSONResponse(
                        status_code=401,
                        content={
                            "detail": "配对令牌缺失或已失效，"
                            "请在电脑端「手机同步」页面重新扫码或输入新令牌。"
                        },
                    )
                recorder = getattr(active, "record_client", None) if active is not None else None
                if callable(recorder):
                    with contextlib.suppress(Exception):
                        recorder(client)
            if request.method == "POST" and path == "/api/mobile/outfit":
                length = request.headers.get("content-length") or ""
                if length.isdigit() and int(length) > _MAX_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "detail": "上传的参考图总大小超过限制（最多 6 张、每张不超过 20 MB）。"
                        },
                    )
        response = await call_next(request)
        if response.status_code < 400:
            domain = domain_for_path(request.method, path)
            if domain is not None:
                with contextlib.suppress(Exception):
                    app.state.notify(domain)
        return response

    @app.exception_handler(SecurityError)
    async def security_error(_request: Request, exc: SecurityError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        language = negotiate(
            request.app.state.config.app.language, request.headers.get("accept-language", "")
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": translate(exc.message_key, language, detail=exc.detail)},
        )

    @app.exception_handler(ProviderFailure)
    async def provider_error(request: Request, exc: ProviderFailure) -> JSONResponse:
        language = negotiate(
            request.app.state.config.app.language, request.headers.get("accept-language", "")
        )
        return JSONResponse(
            status_code=502,
            content={
                "detail": translate(f"provider.{exc.kind}", language, status=exc.status),
                "kind": exc.kind,
            },
        )

    from storyloom.routes import agent, articles, characters, promptlab, settings, writing

    # Image generation (routes.images), backups (routes.backup) and the setup
    # wizard (routes.setup: writes config.toml in the cwd and tests images) are
    # intentionally not mounted on the mobile app.
    app.include_router(mobile_router)
    app.include_router(settings.router)
    app.include_router(articles.router)
    app.include_router(agent.router)
    app.include_router(writing.router)
    app.include_router(characters.router)
    app.include_router(promptlab.router)

    @app.get("/", include_in_schema=False)
    def root(request: Request) -> RedirectResponse:
        query = request.url.query
        return RedirectResponse(url="/m/" + (f"?{query}" if query else ""), status_code=302)

    @app.get("/m", include_in_schema=False)
    def mobile_bare(request: Request) -> RedirectResponse:
        query = request.url.query
        return RedirectResponse(url="/m/" + (f"?{query}" if query else ""), status_code=307)

    app.mount("/m", StaticFiles(directory=STATIC_DIR, html=True), name="mobile")

    return app


__all__ = ["STATIC_DIR", "create_mobile_app"]
