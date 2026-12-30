"""Loopback HTTP integration checks; no external provider is contacted."""

import asyncio
import socket
import threading
import time

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from storyloom.config import ImageConfig, StoryConfig
from storyloom.doctor import run_checks
from storyloom.providers.llm.registry import create_llm


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def serve(app):
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 5
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started
    return server, thread, f"http://127.0.0.1:{port}"


def stop(server, thread):
    server.should_exit = True
    thread.join(timeout=5)
    assert not thread.is_alive()


def test_openai_real_loopback_sse_and_cancellation():
    app = FastAPI()

    @app.get("/models")
    def models():
        return {"data": [{"id": "generic-model"}]}

    @app.post("/v1/chat/completions")
    async def chat(request: Request):
        async def events():
            for index in range(100):
                if await request.is_disconnected():
                    break
                yield f'data: {{"choices":[{{"delta":{{"content":"token{index} "}}}}]}}\n\n'
                await asyncio.sleep(0.01)
            yield "data: [DONE]\n\n"

        from fastapi.responses import StreamingResponse

        return StreamingResponse(events(), media_type="text/event-stream")

    server, thread, base_url = serve(app)
    try:
        config = StoryConfig.model_validate(
            {"llm": {"base_url": base_url, "model": "generic-model"}}
        )

        async def verify():
            provider = create_llm(config.llm)
            assert (await provider.health())["ok"] is True
            stream = await provider.chat([{"role": "user", "content": "test"}])
            first = await anext(stream)
            await stream.aclose()
            return first

        assert asyncio.run(verify()) == "token0 "
    finally:
        stop(server, thread)


def test_comfyui_and_a1111_real_loopback_doctor_and_safe_errors():
    app = FastAPI()

    @app.get("/system_stats")
    def comfy_health():
        return {"system": {"os": "generic"}}

    @app.get("/sdapi/v1/options")
    def a1111_health():
        return {"sd_model_checkpoint": "generic-model"}

    @app.post("/prompt")
    def comfy_generate():
        return JSONResponse({"error": "private provider body"}, status_code=500)

    @app.post("/sdapi/v1/txt2img")
    def a1111_generate():
        return JSONResponse({"error": "private provider body"}, status_code=500)

    server, thread, base_url = serve(app)
    try:
        for provider in ("comfyui", "a1111"):
            config = StoryConfig.model_validate(
                {
                    "app": {"demo_mode": True},
                    "llm": {"provider": "demo", "model": "local-demo"},
                    "image": {"provider": provider, "base_url": base_url},
                }
            )
            checks = asyncio.run(run_checks(config))
            image_check = next(check for check in checks if check.name == "Image connection")
            assert image_check.ok, image_check

        from storyloom.providers.errors import ProviderFailure
        from storyloom.providers.image.a1111 import A1111Provider
        from storyloom.providers.image.comfyui import ComfyUIProvider

        config = StoryConfig.model_validate(
            {"image": {"provider": "comfyui", "base_url": base_url}}
        )
        for provider in (
            ComfyUIProvider(config.image, config),
            A1111Provider(ImageConfig(provider="a1111", base_url=base_url)),
        ):
            try:
                asyncio.run(provider.generate({"positive": "generic scene"}))
            except ProviderFailure as exc:
                assert exc.kind == "http"
                assert "private provider body" not in str(exc)
            else:
                raise AssertionError("Expected a sanitized provider failure")
    finally:
        stop(server, thread)
