"""FastAPI application factory and local server runner."""

from __future__ import annotations

import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from storyloom import __version__
from storyloom.config import ConfigurationError, StoryConfig, is_loopback_host, load_config
from storyloom.db import Database
from storyloom.errors import AppError
from storyloom.i18n import negotiate, translate
from storyloom.providers.errors import ProviderFailure
from storyloom.security import SecurityError

WEB_DIR = Path(__file__).with_name("web")


def create_app(config: StoryConfig | None = None, *, desktop: bool = False) -> FastAPI:
    selected = config or load_config()
    database = Database(selected.data_dir)
    database.initialize()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.database = database
        app.state.config = selected
        app.state.jobs.start()
        try:
            yield
        finally:
            await app.state.jobs.stop()

    app = FastAPI(
        title="StoryLoom",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.config = selected
    app.state.database = database
    app.state.desktop = desktop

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

    from storyloom.routes import (
        agent,
        articles,
        backup,
        characters,
        images,
        promptlab,
        settings,
        setup,
        writing,
    )
    from storyloom.services.images import ImageService
    from storyloom.services.jobs import JobQueue

    app.state.jobs = JobQueue(database)
    app.state.jobs.register(
        "image.generate",
        lambda payload: ImageService(database, app.state.config).generate(payload),
    )
    app.include_router(setup.router)
    app.include_router(settings.router)
    app.include_router(articles.router)
    app.include_router(agent.router)
    app.include_router(writing.router)
    app.include_router(characters.router)
    app.include_router(promptlab.router)
    app.include_router(images.router)
    app.include_router(backup.router)

    if selected.app.demo_mode:
        from storyloom.demo import seed_demo

        seed_demo(database)

    @app.get("/api/health")
    def health() -> dict:
        return {"ok": True, "version": __version__, "demo": app.state.config.app.demo_mode}

    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        return FileResponse(WEB_DIR / "templates" / "index.html")

    return app


def run(demo: bool = False) -> None:
    try:
        config = load_config(demo=demo)
        app = create_app(config)
    except ConfigurationError as exc:
        raise SystemExit(str(exc)) from exc
    url = f"http://{config.app.host}:{config.app.port}"
    if not is_loopback_host(config.app.host):
        print(
            "WARNING: StoryLoom is exposed beyond this machine. Use a firewall and trusted network."
        )
    print(f"StoryLoom is available at {url}")
    timer = threading.Timer(1.0, lambda: webbrowser.open(url))
    timer.daemon = True
    timer.start()
    uvicorn.run(app, host=config.app.host, port=config.app.port, log_level="info")
