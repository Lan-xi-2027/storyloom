"""Real uvicorn smoke test for static assets, demo APIs, and streaming writing."""

import asyncio
import json
import threading
import time

import httpx
import uvicorn

from storyloom.app import create_app
from tests.test_bootstrap import demo_config
from tests.test_http_providers import free_port


def test_real_uvicorn_demo_pages_and_sse(tmp_path):
    config = demo_config(tmp_path)
    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(config), host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 5
        while not server.started and time.monotonic() < deadline:
            time.sleep(0.02)
        assert server.started

        async def verify():
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as client:
                health = await client.get("/api/health")
                assert health.status_code == 200
                assert health.json()["demo"] is True
                for path in (
                    "/",
                    "/static/js/app.js",
                    "/static/js/pages/promptlab.js",
                    "/static/css/app.css",
                    "/api/articles",
                    "/api/promptlab/styles",
                    "/api/settings",
                ):
                    response = await client.get(path)
                    assert response.status_code == 200, path
                async with client.stream(
                    "POST",
                    "/api/writing/generate",
                    json={"mode": "continue", "text": "The quiet station waited."},
                ) as response:
                    assert response.status_code == 200
                    text = ""
                    event = ""
                    async for line in response.aiter_lines():
                        if line.startswith("event:"):
                            event = line[6:].strip()
                        if line.startswith("data:") and event == "delta":
                            text += json.loads(line[5:])["text"]
                    assert "station lights" in text

        asyncio.run(verify())
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()
