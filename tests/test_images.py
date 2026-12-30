import asyncio
import base64
import json
import time

import httpx
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.config import ImageConfig
from storyloom.providers.image.a1111 import A1111Provider, txt2img_payload
from storyloom.providers.image.comfyui import ComfyUIProvider, WorkflowError, inject_bindings
from tests.test_bootstrap import demo_config

WORKFLOW = {
    "6": {"inputs": {"text": "old", "clip": ["4", 1]}},
    "7": {"inputs": {"text": "bad", "clip": ["4", 1]}},
    "3": {"inputs": {"seed": 1}},
    "5": {"inputs": {"width": 512, "height": 512}},
}


def test_comfyui_bindings_do_not_mutate_template():
    result = inject_bindings(
        WORKFLOW,
        {"positive": "6.text", "negative": "7.text", "seed": "3.seed"},
        {"positive": "new", "negative": "none", "seed": 99},
    )
    assert result["6"]["inputs"]["text"] == "new"
    assert result["7"]["inputs"]["text"] == "none"
    assert result["3"]["inputs"]["seed"] == 99
    assert WORKFLOW["6"]["inputs"]["text"] == "old"


def test_comfyui_rejects_missing_node_and_field():
    for binding in ("99.text", "6.missing", "broken"):
        try:
            inject_bindings(WORKFLOW, {"positive": binding}, {"positive": "x"})
            raise AssertionError("Expected WorkflowError")
        except WorkflowError:
            pass


def test_a1111_payload_uses_only_english_fields():
    config = ImageConfig(provider="a1111", base_url="http://127.0.0.1:7860")
    payload = txt2img_payload(
        config,
        {"positive": "quiet lake", "negative": "text", "seed": 12, "width": 832, "height": 1216},
    )
    assert payload["prompt"] == "quiet lake"
    assert payload["negative_prompt"] == "text"
    assert payload["width"] == 832
    assert payload["sampler_name"] == "Euler a"


def test_a1111_decodes_provider_response():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "images": [base64.b64encode(b"png-data").decode()],
                "info": json.dumps({"seed": 44, "sd_model_name": "generic-model"}),
            },
        )
    )
    config = ImageConfig(provider="a1111", base_url="http://local")
    provider = A1111Provider(config)

    async def run():
        original = provider._client
        provider._client = lambda: httpx.AsyncClient(transport=transport, base_url="http://local")
        try:
            return await provider.generate({"positive": "x"})
        finally:
            provider._client = original

    result = asyncio.run(run())
    assert result[0]["seed"] == 44
    assert result[0]["model"] == "generic-model"


def test_demo_image_job_and_library(tmp_path):
    with TestClient(create_app(demo_config(tmp_path))) as client:
        response = client.post(
            "/api/images/generate",
            json={"positive": "a quiet station", "negative": "text", "seed": 7},
        )
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        for _ in range(100):
            job = client.get(f"/api/images/jobs/{job_id}").json()
            if job["status"] in {"succeeded", "failed"}:
                break
            time.sleep(0.02)
        assert job["status"] == "succeeded", job
        images = client.get("/api/images").json()["items"]
        assert len(images) == 1
        assert images[0]["seed"] == 7
        file_response = client.get(f"/api/images/{images[0]['id']}/file")
        assert file_response.status_code == 200
        assert b"StoryLoom demo" in file_response.content


def test_comfyui_submit_history_and_download(tmp_path):
    submitted = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/prompt":
            submitted.update(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "job-1"})
        if request.url.path == "/history/job-1":
            return httpx.Response(
                200,
                json={
                    "job-1": {
                        "status": {"completed": True},
                        "outputs": {"9": {"images": [{"filename": "scene.png"}]}},
                    }
                },
            )
        if request.url.path == "/view":
            return httpx.Response(200, content=b"image-bytes")
        return httpx.Response(404)

    workflow = tmp_path / "workflow.json"
    workflow.write_text(json.dumps(WORKFLOW), encoding="utf-8")
    config = demo_config(tmp_path)
    config.image.provider = "comfyui"
    config.image.base_url = "http://local"
    config.image.workflow = str(workflow)
    provider = ComfyUIProvider(config.image, config)

    async def run():
        provider._client = lambda: httpx.AsyncClient(
            transport=httpx.MockTransport(handler), base_url="http://local"
        )
        return await provider.generate(
            {"positive": "new scene", "negative": "text", "seed": 8, "width": 1024, "height": 1024}
        )

    result = asyncio.run(run())
    assert submitted["prompt"]["6"]["inputs"]["text"] == "new scene"
    assert submitted["client_id"]
    assert base64.b64decode(result[0]["content"]) == b"image-bytes"
