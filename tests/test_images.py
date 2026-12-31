import asyncio
import base64
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.config import ImageConfig, StoryConfig
from storyloom.db import Database
from storyloom.providers.image.a1111 import A1111Provider, txt2img_payload
from storyloom.providers.image.comfyui import (
    ComfyUIProvider,
    WorkflowError,
    autodetect_bindings,
    convert_ui_workflow,
    inject_bindings,
    resolve_bindings,
)
from storyloom.providers.image.detect import (
    A1111_DEFAULT_URL,
    COMFYUI_DEFAULT_URL,
    adopt_local_image_backend,
    detect_local_image_backend,
)
from storyloom.providers.image.openai import (
    OpenAICompatibleImageProvider,
    api_url,
    image_payload,
)
from storyloom.services.images import ImageService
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


def test_comfyui_autodetects_bindings_from_preset_workflow():
    from pathlib import Path

    preset = Path(__file__).resolve().parents[1] / "presets" / "workflows" / "sdxl_txt2img.json"
    workflow = json.loads(preset.read_text(encoding="utf-8"))
    bindings = autodetect_bindings(workflow)
    assert bindings["positive"] == "6.text"
    assert bindings["negative"] == "7.text"
    assert bindings["seed"] == "3.seed"
    assert bindings["width"] == "5.width"
    assert bindings["height"] == "5.height"
    assert bindings["steps"] == "3.steps"


def test_comfyui_autodetects_flux_style_workflow_without_negative():
    workflow = {
        "1": {"class_type": "CLIPTextEncode", "inputs": {"text": "a cat", "clip": ["2", 0]}},
        "2": {"class_type": "DualCLIPLoader", "inputs": {"clip_name1": "t5"}},
        "3": {
            "class_type": "BasicGuider",
            "inputs": {"conditioning": ["1", 0], "model": ["4", 0]},
        },
        "4": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux.safetensors"}},
        "5": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
        "6": {
            "class_type": "SamplerCustomAdvanced",
            "inputs": {
                "noise": ["5", 0],
                "guider": ["3", 0],
                "sampler": ["7", 0],
                "sigmas": ["8", 0],
                "latent_image": ["9", 0],
            },
        },
        "9": {
            "class_type": "EmptySD3LatentImage",
            "inputs": {"width": 1024, "height": 1024, "batch_size": 1},
        },
    }
    bindings = autodetect_bindings(workflow)
    assert bindings["positive"] == "1.text"
    assert bindings["seed"] == "5.noise_seed"
    assert bindings["width"] == "9.width"
    assert bindings["height"] == "9.height"
    assert "negative" not in bindings


OBJECT_INFO = {
    "CheckpointLoaderSimple": {
        "input": {"required": {"ckpt_name": [["model.safetensors"], {"default": ""}]}}
    },
    "CLIPTextEncode": {
        "input": {"required": {"text": ["STRING", {"multiline": True}], "clip": ["CLIP"]}}
    },
    "EmptyLatentImage": {
        "input": {
            "required": {
                "width": ["INT", {"default": 512}],
                "height": ["INT", {"default": 512}],
                "batch_size": ["INT", {"default": 1}],
            }
        }
    },
    "KSampler": {
        "input": {
            "required": {
                "model": ["MODEL"],
                "seed": ["INT", {"default": 0, "control_after_generate": True}],
                "steps": ["INT", {"default": 20}],
                "cfg": ["FLOAT", {"default": 8.0}],
                "sampler_name": [["euler", "dpmpp_2m"]],
                "scheduler": [["normal", "karras"]],
                "positive": ["CONDITIONING"],
                "negative": ["CONDITIONING"],
                "latent_image": ["LATENT"],
                "denoise": ["FLOAT", {"default": 1.0}],
            }
        }
    },
    "SaveImage": {
        "input": {"required": {"images": ["IMAGE"], "filename_prefix": ["STRING", {"default": ""}]}}
    },
}

UI_WORKFLOW = {
    "nodes": [
        {
            "id": 4,
            "type": "CheckpointLoaderSimple",
            "widgets_values": ["local.safetensors"],
            "inputs": [],
        },
        {
            "id": 6,
            "type": "CLIPTextEncode",
            "widgets_values": ["old positive"],
            "inputs": [{"name": "clip", "link": 1}],
        },
        {
            "id": 7,
            "type": "CLIPTextEncode",
            "widgets_values": ["old negative"],
            "inputs": [{"name": "clip", "link": 2}],
        },
        {
            "id": 5,
            "type": "EmptyLatentImage",
            "widgets_values": [512, 512, 1],
            "inputs": [],
        },
        {
            "id": 3,
            "type": "KSampler",
            "widgets_values": [100, "randomize", 20, 8.0, "euler", "normal", 1.0],
            "inputs": [
                {"name": "model", "link": 3},
                {"name": "positive", "link": 4},
                {"name": "negative", "link": 5},
                {"name": "latent_image", "link": 6},
            ],
        },
        {
            "id": 9,
            "type": "SaveImage",
            "widgets_values": ["StoryLoom"],
            "inputs": [{"name": "images", "link": 7}],
        },
    ],
    "links": [
        [1, 4, 1, 6, 0, "CLIP"],
        [2, 4, 1, 7, 0, "CLIP"],
        [3, 4, 0, 3, 0, "MODEL"],
        [4, 6, 0, 3, 1, "CONDITIONING"],
        [5, 7, 0, 3, 2, "CONDITIONING"],
        [6, 5, 0, 3, 3, "LATENT"],
        [7, 3, 0, 9, 0, "IMAGE"],
    ],
}


def test_convert_ui_workflow_maps_widgets_and_links():
    converted = convert_ui_workflow(UI_WORKFLOW, OBJECT_INFO)
    assert converted["6"]["inputs"]["text"] == "old positive"
    sampler = converted["3"]["inputs"]
    assert sampler["seed"] == 100
    assert sampler["steps"] == 20
    assert sampler["sampler_name"] == "euler"
    assert sampler["positive"] == ["6", 0]
    assert sampler["latent_image"] == ["5", 0]
    assert converted["5"]["inputs"] == {"width": 512, "height": 512, "batch_size": 1}
    bindings = autodetect_bindings(converted)
    assert bindings["positive"] == "6.text"
    assert bindings["negative"] == "7.text"
    assert bindings["seed"] == "3.seed"


def test_resolve_bindings_ignores_stale_explicit_entries():
    workflow = {
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "old"}},
        "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "bad"}},
    }
    resolved = resolve_bindings(
        workflow, {"positive": "999.text", "negative": "7.text", "seed": "6.missing"}
    )
    assert resolved["positive"] == "6.text"
    assert resolved["negative"] == "7.text"
    assert "seed" not in resolved


def test_comfyui_ui_workflow_generate_with_local_model(tmp_path):
    submitted = {}
    object_info_paths = {
        f"/object_info/{name}": httpx.Response(200, json={name: info})
        for name, info in OBJECT_INFO.items()
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in object_info_paths:
            return object_info_paths[path]
        if path == "/models/checkpoints":
            return httpx.Response(200, json=["local.safetensors"])
        if path == "/prompt":
            submitted.update(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "job-ui"})
        if path == "/history/job-ui":
            return httpx.Response(
                200,
                json={
                    "job-ui": {
                        "status": {"completed": True},
                        "outputs": {"9": {"images": [{"filename": "ui.png", "type": "output"}]}},
                    }
                },
            )
        if path == "/view":
            return httpx.Response(200, content=b"ui-image")
        return httpx.Response(404)

    workflow = tmp_path / "ui-workflow.json"
    workflow.write_text(json.dumps(UI_WORKFLOW), encoding="utf-8")
    config = demo_config(tmp_path)
    config.image.provider = "comfyui"
    config.image.base_url = "http://local"
    config.image.workflow = str(workflow)
    provider = ComfyUIProvider(config.image, config)
    provider._client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://local"
    )
    result = asyncio.run(
        provider.generate(
            {
                "positive": "new positive",
                "negative": "new negative",
                "seed": 8,
                "width": 1024,
                "height": 1216,
            }
        )
    )
    prompt = submitted["prompt"]
    assert prompt["6"]["inputs"]["text"] == "new positive"
    assert prompt["7"]["inputs"]["text"] == "new negative"
    assert prompt["3"]["inputs"]["seed"] == 8
    assert prompt["3"]["inputs"]["steps"] == 20
    assert prompt["5"]["inputs"]["width"] == 1024
    assert prompt["5"]["inputs"]["height"] == 1216
    assert prompt["4"]["inputs"]["ckpt_name"] == "local.safetensors"
    assert base64.b64decode(result[0]["content"]) == b"ui-image"


def test_comfyui_checkpoint_uses_configured_model_and_random_seed(tmp_path):
    submitted = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/prompt":
            submitted.update(json.loads(request.content))
            return httpx.Response(200, json={"prompt_id": "job-cfg"})
        if request.url.path == "/history/job-cfg":
            return httpx.Response(
                200,
                json={
                    "job-cfg": {
                        "status": {"completed": True},
                        "outputs": {"9": {"images": [{"filename": "x.png"}]}},
                    }
                },
            )
        if request.url.path == "/view":
            return httpx.Response(200, content=b"x")
        return httpx.Response(404)

    workflow = tmp_path / "workflow.json"
    workflow.write_text(json.dumps(WORKFLOW), encoding="utf-8")
    config = demo_config(tmp_path)
    config.image.provider = "comfyui"
    config.image.base_url = "http://local"
    config.image.workflow = str(workflow)
    config.image.model = ""
    provider = ComfyUIProvider(config.image, config)
    provider._client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://local"
    )
    result = asyncio.run(provider.generate({"positive": "x", "seed": -1}))
    assert submitted["prompt"]["3"]["inputs"]["seed"] >= 0
    assert result[0]["seed"] == submitted["prompt"]["3"]["inputs"]["seed"]

    config.image.model = "override.safetensors"
    workflow_api = tmp_path / "api.json"
    workflow_api.write_text(
        json.dumps(
            {
                "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "old"}},
                "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "old"}},
                "3": {"class_type": "KSampler", "inputs": {"positive": ["6", 0], "seed": 1}},
            }
        ),
        encoding="utf-8",
    )
    config.image.workflow = str(workflow_api)
    provider = ComfyUIProvider(config.image, config)
    provider._client = lambda: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://local"
    )
    asyncio.run(provider.generate({"positive": "y", "seed": 3}))
    assert submitted["prompt"]["4"]["inputs"]["ckpt_name"] == "override.safetensors"
    assert submitted["prompt"]["6"]["inputs"]["text"] == "y"


def test_a1111_payload_applies_checkpoint_override():
    config = ImageConfig(provider="a1111", base_url="http://127.0.0.1:7860", model="local.ckpt")
    payload = txt2img_payload(config, {"positive": "x"})
    assert payload["override_settings"] == {"sd_model_checkpoint": "local.ckpt"}
    plain = txt2img_payload(
        ImageConfig(provider="a1111", base_url="http://127.0.0.1:7860"), {"positive": "x"}
    )
    assert "override_settings" not in plain


def test_openai_compatible_image_provider_payload_and_generate():
    config = ImageConfig(provider="openai", base_url="http://127.0.0.1:8080", model="sd")
    payload = image_payload(config, {"positive": "a lake", "width": 832, "height": 1216})
    assert payload["prompt"] == "a lake"
    assert payload["size"] == "832x1216"
    assert payload["model"] == "sd"
    assert payload["response_format"] == "b64_json"
    assert api_url("http://127.0.0.1:8080", "/images/generations") == (
        "http://127.0.0.1:8080/v1/images/generations"
    )
    assert api_url("http://127.0.0.1:8080/v1", "/images/generations") == (
        "http://127.0.0.1:8080/v1/images/generations"
    )
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [{"b64_json": base64.b64encode(b"openai-image").decode()}],
                "model": "sd",
            },
        )

    provider = OpenAICompatibleImageProvider(config)
    provider._client = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler), headers={})
    result = asyncio.run(provider.generate({"positive": "a lake", "seed": 5}))
    assert seen["path"] == "/v1/images/generations"
    assert seen["payload"]["prompt"] == "a lake"
    assert base64.b64decode(result[0]["content"]) == b"openai-image"
    assert result[0]["model"] == "sd"


def test_image_config_normalizes_url_and_requires_openai_base_url():
    config = ImageConfig(provider="comfyui", base_url="127.0.0.1:8188")
    assert config.base_url == "http://127.0.0.1:8188"
    assert config.bindings == {}
    assert config.model == ""
    assert config.auto_detect is True
    try:
        StoryConfig.model_validate({"image": {"provider": "openai", "base_url": ""}})
        raise AssertionError("Expected missing base URL to be rejected")
    except ValueError:
        pass


def test_detect_local_image_backend_checks_comfyui_then_a1111():
    def comfy(request):
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"os": "win32"}})
        return httpx.Response(404)

    assert detect_local_image_backend(transport=httpx.MockTransport(comfy)) == (
        "comfyui",
        COMFYUI_DEFAULT_URL,
    )

    def a1111(request):
        if request.url.path == "/sdapi/v1/sd-models":
            return httpx.Response(200, json=[{"title": "local-model"}])
        return httpx.Response(404)

    assert detect_local_image_backend(transport=httpx.MockTransport(a1111)) == (
        "a1111",
        A1111_DEFAULT_URL,
    )
    none = httpx.MockTransport(lambda request: httpx.Response(503))
    assert detect_local_image_backend(transport=none) is None


def test_adopt_local_image_backend_respects_auto_detect(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "storyloom.providers.image.detect.detect_local_image_backend",
        lambda **_: ("comfyui", COMFYUI_DEFAULT_URL),
    )
    config = demo_config(tmp_path)
    config.image = config.image.model_copy(
        update={"provider": "none", "base_url": "", "auto_detect": True}
    )
    assert adopt_local_image_backend(config) == "comfyui"
    assert config.image.provider == "comfyui"
    assert config.image.base_url == COMFYUI_DEFAULT_URL

    disabled = demo_config(tmp_path)
    disabled.image = disabled.image.model_copy(
        update={"provider": "none", "base_url": "", "auto_detect": False}
    )
    assert adopt_local_image_backend(disabled) is None
    assert disabled.image.provider == "none"


def test_image_service_auto_enables_a_detected_local_backend(tmp_path, monkeypatch):
    config = demo_config(tmp_path)
    config.image = config.image.model_copy(
        update={"provider": "none", "base_url": "", "auto_detect": True}
    )
    monkeypatch.setattr(
        "storyloom.providers.image.detect.detect_local_image_backend",
        lambda **_: ("comfyui", COMFYUI_DEFAULT_URL),
    )

    class FakeProvider:
        async def generate(self, payload):
            return [
                {
                    "filename": "auto.png",
                    "content": base64.b64encode(b"auto-image").decode(),
                    "seed": 5,
                    "model": "fake-model",
                }
            ]

    monkeypatch.setattr(
        "storyloom.services.images.create_image",
        lambda image_config, story_config: FakeProvider(),
    )
    database = Database(config.data_dir)
    database.initialize()
    service = ImageService(database, config)
    result = asyncio.run(service.generate({"positive": "x", "seed": 5}))
    assert result["image_ids"]
    record = service.list()[0]
    assert record["backend"] == "comfyui"
    assert record["status"] == "completed"
    assert record["model"] == "fake-model"
    assert config.image.provider == "comfyui"


def test_image_service_explains_disabled_without_local_backend(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "storyloom.providers.image.detect.detect_local_image_backend", lambda **_: None
    )
    config = demo_config(tmp_path)
    config.image = config.image.model_copy(update={"provider": "none", "auto_detect": True})
    database = Database(config.data_dir)
    database.initialize()
    service = ImageService(database, config)
    with pytest.raises(ValueError, match="disabled"):
        asyncio.run(service.generate({"positive": "x"}))
    record = service.list()[0]
    assert record["status"] == "failed"
    assert record["backend"] == "none"
    assert "No local ComfyUI" in record["error"]


def test_native_test_image_is_not_ok_when_no_backend_is_available(tmp_path, monkeypatch):
    from storyloom.native.runtime import NativeRuntime

    monkeypatch.setattr(
        "storyloom.providers.image.detect.detect_local_image_backend", lambda **_: None
    )
    config = demo_config(tmp_path)
    config.image = config.image.model_copy(update={"provider": "none", "auto_detect": True})
    probe = NativeRuntime.__new__(NativeRuntime)
    probe.config = config
    result = probe.test_image()
    assert result["ok"] is False
    assert result["kind"] == "disabled"
    assert "No local ComfyUI" in result["detail"]
