"""Local image deployment assistant: catalog, recommendations, downloads, ComfyUI, service."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from storyloom.config import StoryConfig
from storyloom.localgen import (
    DownloadError,
    LocalImageService,
    get_download_manager,
    load_catalog,
    recommend_models,
)
from storyloom.localgen import catalog as catalog_module
from storyloom.localgen import comfy as comfy_module
from storyloom.localgen import downloads as downloads_module
from storyloom.localgen import service as service_module

PROJECT_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_MODELS = {
    "sd15": {
        "filename": "v1-5-pruned-emaonly.safetensors",
        "repo": "stable-diffusion-v1-5/stable-diffusion-v1-5",
        "size_bytes": 4265146304,
        "sha256": "6ce0161689b3853acaa03779ec93eafe75a02f4ced659bee03f50797806fa2fa",
        "min_vram_gb": 4,
        "recommended_vram_gb": 6,
        "min_ram_gb": 8,
        "recommended_ram_gb": 12,
        "quality": 1,
        "workflow": "presets/workflows/sdxl_txt2img.json",
        "sample": (512, 512),
    },
    "sdxl": {
        "filename": "sd_xl_base_1.0.safetensors",
        "repo": "stabilityai/stable-diffusion-xl-base-1.0",
        "size_bytes": 6938078334,
        "sha256": "31e35c80fc4829d14f90153f4c74cd59c90b779f6afe05a74cd6120b893f7e5b",
        "min_vram_gb": 6,
        "recommended_vram_gb": 8,
        "min_ram_gb": 16,
        "recommended_ram_gb": 24,
        "quality": 2,
        "workflow": "presets/workflows/sdxl_txt2img.json",
        "sample": (1024, 1024),
    },
    "animagine": {
        "filename": "animagine-xl-4.0-opt.safetensors",
        "repo": "cagliostrolab/animagine-xl-4.0",
        "size_bytes": 6938350040,
        "sha256": "6327eca98bfb6538dd7a4edce22484a1bbc57a8cff6b11d075d40da1afb847ac",
        "min_vram_gb": 6,
        "recommended_vram_gb": 8,
        "min_ram_gb": 16,
        "recommended_ram_gb": 24,
        "quality": 3,
        "workflow": "presets/workflows/sdxl_txt2img.json",
        "sample": (1024, 1024),
    },
    "illustrious": {
        "filename": "Illustrious-XL-v1.1.safetensors",
        "repo": "OnomaAIResearch/Illustrious-XL-v1.1",
        "size_bytes": 6938040728,
        "sha256": "536863e9f0c13b0ce834e2f8a19ada425ee4f722c0ad3d0051ec7e6adaa8156c",
        "min_vram_gb": 6,
        "recommended_vram_gb": 8,
        "min_ram_gb": 16,
        "recommended_ram_gb": 24,
        "quality": 3,
        "workflow": "presets/workflows/sdxl_txt2img.json",
        "sample": (1024, 1024),
    },
    "sd35": {
        "filename": "sd3.5_large_fp8_scaled.safetensors",
        "repo": "Comfy-Org/stable-diffusion-3.5",
        "size_bytes": 14934922866,
        "sha256": "5ad94d6f951556b1ab6b75930fd4effbafaf3130fe9df440e7f2d05a220dd1be",
        "min_vram_gb": 12,
        "recommended_vram_gb": 16,
        "min_ram_gb": 24,
        "recommended_ram_gb": 32,
        "quality": 4,
        "workflow": "presets/workflows/sd35_txt2img.json",
        "sample": (1024, 1024),
    },
    "flux-schnell": {
        "filename": "flux1-schnell-fp8.safetensors",
        "repo": "Comfy-Org/Flux-1-Schnell",
        "size_bytes": 17236328572,
        "sha256": "ead426278b49030e9da5df862994f25ce94ab2ee4df38b556ddddb3db093bf72",
        "min_vram_gb": 12,
        "recommended_vram_gb": 16,
        "min_ram_gb": 24,
        "recommended_ram_gb": 32,
        "quality": 5,
        "workflow": "presets/workflows/flux_schnell_txt2img.json",
        "sample": (1024, 1024),
    },
    "flux-dev": {
        "filename": "flux1-dev-fp8.safetensors",
        "repo": "Comfy-Org/Flux-1-Dev",
        "size_bytes": 17246524772,
        "sha256": "8e91b68084b53a7fc44ed2a3756d821e355ac1a7b6fe29be760c1db532f3d88a",
        "min_vram_gb": 16,
        "recommended_vram_gb": 24,
        "min_ram_gb": 32,
        "recommended_ram_gb": 48,
        "quality": 6,
        "workflow": "presets/workflows/flux_dev_txt2img.json",
        "sample": (1024, 1024),
    },
}


# ---------------------------------------------------------------------------
# Catalog
# ---------------------------------------------------------------------------


def test_catalog_contains_the_seven_verified_models():
    catalog = load_catalog()
    ids = [model["id"] for model in catalog["models"]]
    assert ids == list(EXPECTED_MODELS)
    by_id = {model["id"]: model for model in catalog["models"]}
    for model_id, expected in EXPECTED_MODELS.items():
        model = by_id[model_id]
        for key in ("filename", "repo", "size_bytes", "sha256", "quality", "workflow"):
            assert model[key] == expected[key], (model_id, key)
        for key in (
            "min_vram_gb",
            "recommended_vram_gb",
            "min_ram_gb",
            "recommended_ram_gb",
        ):
            assert model[key] == expected[key], (model_id, key)
        url = model["url"]
        assert url.startswith("https://huggingface.co/")
        assert url == f"https://huggingface.co/{model['repo']}/resolve/main/{model['filename']}"
        assert model["mirror_url"] == (
            f"https://hf-mirror.com/{model['repo']}/resolve/main/{model['filename']}"
        )
        sha = model["sha256"]
        assert len(sha) == 64 and all(ch in "0123456789abcdef" for ch in sha)
        assert (model["sample_width"], model["sample_height"]) == expected["sample"]
        assert model["dest"] == "checkpoints"
        assert model["download_page"] == f"https://huggingface.co/{model['repo']}"
        assert model["name"] and model["license"]
    assert by_id["sd15"]["cpu_capable"] is True
    for model_id in EXPECTED_MODELS:
        if model_id != "sd15":
            assert by_id[model_id]["cpu_capable"] is False


@pytest.mark.parametrize("workflow", sorted({m["workflow"] for m in EXPECTED_MODELS.values()}))
def test_workflow_files_exist_in_both_locations_and_use_core_nodes(workflow):
    name = Path(workflow).name
    for folder in (
        PROJECT_ROOT / "presets" / "workflows",
        PROJECT_ROOT / "src" / "storyloom" / "resources" / "workflows",
    ):
        path = folder / name
        assert path.is_file(), path
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["4"]["class_type"] == "CheckpointLoaderSimple"
        assert data["4"]["inputs"]["ckpt_name"] == "YOUR_MODEL.safetensors"
        assert data["3"]["class_type"] == "KSampler"
        assert data["8"]["class_type"] == "VAEDecode"
        assert data["9"]["class_type"] == "SaveImage"
        assert data["6"]["class_type"] == "CLIPTextEncode"
        assert data["7"]["class_type"] == "CLIPTextEncode"


def test_workflow_specific_node_shapes():
    def load(name):
        path = PROJECT_ROOT / "presets" / "workflows" / name
        return json.loads(path.read_text(encoding="utf-8"))

    sdxl = load("sdxl_txt2img.json")
    assert sdxl["5"]["class_type"] == "EmptyLatentImage"
    sd35 = load("sd35_txt2img.json")
    assert sd35["5"]["class_type"] == "EmptySD3LatentImage"
    assert sd35["3"]["inputs"]["steps"] == 20
    assert sd35["3"]["inputs"]["cfg"] == 4.0
    assert sd35["3"]["inputs"]["scheduler"] == "sgm_uniform"
    schnell = load("flux_schnell_txt2img.json")
    assert schnell["5"]["class_type"] == "EmptySD3LatentImage"
    assert schnell["3"]["inputs"]["steps"] == 4
    assert schnell["3"]["inputs"]["cfg"] == 1.0
    assert schnell["3"]["inputs"]["scheduler"] == "simple"
    assert schnell["7"]["inputs"]["text"] == ""
    dev = load("flux_dev_txt2img.json")
    assert dev["3"]["inputs"]["steps"] == 20
    assert dev["10"]["class_type"] == "FluxGuidance"
    assert dev["10"]["inputs"]["guidance"] == 3.5
    assert dev["3"]["inputs"]["positive"] == ["10", 0]
    assert dev["6"]["inputs"]["text"]


def test_catalog_rejects_malformed_data(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema": 1, "models": [{"id": "x"}]}), encoding="utf-8")
    with pytest.raises(catalog_module.CatalogError):
        catalog_module.load_catalog(bad)
    with pytest.raises(ValueError) as caught:
        catalog_module.get_model(load_catalog(), "does-not-exist")
    assert "sd15" in str(caught.value)
    assert isinstance(caught.value, catalog_module.ModelNotFoundError)


# ---------------------------------------------------------------------------
# Recommendations
# ---------------------------------------------------------------------------


def hw(vram: float, ram: float = 32.0, disk: float = 500.0, *, gpu: bool = True) -> dict:
    return {
        "platform": "Test",
        "cpu": "Test CPU",
        "cpu_threads": 8,
        "ram_gb": ram,
        "gpu_name": "Test GPU" if gpu else "",
        "vram_gb": vram,
        "gpu_count": 1 if gpu else 0,
        "has_gpu": gpu,
        "disk_free_gb": disk,
        "disk_total_gb": disk,
        "models_dir": "",
    }


CATALOG = load_catalog()


@pytest.mark.parametrize(
    ("vram", "ram", "expected"),
    [
        (4.0, 16.0, "sd15"),
        (8.0, 32.0, "animagine"),
        (12.0, 32.0, "flux-schnell"),
        (16.0, 48.0, "flux-dev"),
    ],
)
def test_recommend_models_primary_by_hardware(vram, ram, expected):
    result = recommend_models(CATALOG, hw(vram, ram))
    assert result["primary"]["id"] == expected
    assert result["recommended_id"] == expected
    assert result["models"][0]["id"] == expected
    assert result["models"][0]["recommended"] is True
    assert sum(1 for model in result["models"] if model["recommended"]) == 1


def test_recommend_models_fit_labels_and_reasons():
    result = recommend_models(CATALOG, hw(8.0, 24.0))
    by_id = {model["id"]: model for model in result["models"]}
    assert by_id["animagine"]["fit"] == "great"
    assert "8 GB VRAM" in by_id["animagine"]["fit_reason_en"]
    assert by_id["sd15"]["fit"] == "great"
    assert by_id["sdxl"]["fit"] == "great"
    assert by_id["illustrious"]["fit"] == "great"
    assert by_id["flux-schnell"]["fit"] == "unsupported"
    assert "12 GB VRAM" in by_id["flux-schnell"]["fit_reason_en"]
    assert "8 GB" in by_id["flux-schnell"]["fit_reason_en"]
    assert by_id["flux-dev"]["fit"] == "unsupported"
    assert by_id["animagine"]["download_bytes"] == 6938350040
    assert by_id["animagine"]["installed"] is False


def test_recommend_models_runs_but_below_recommended():
    result = recommend_models(CATALOG, hw(6.0, 16.0))
    by_id = {model["id"]: model for model in result["models"]}
    assert by_id["animagine"]["fit"] == "runs"
    assert "6 GB VRAM" in by_id["animagine"]["fit_reason_en"]
    assert "8 GB recommended" in by_id["animagine"]["fit_reason_en"]
    assert result["primary"]["id"] == "animagine"


def test_recommend_models_no_gpu_runs_sd15_on_cpu():
    result = recommend_models(CATALOG, hw(0.0, 12.0, gpu=False))
    by_id = {model["id"]: model for model in result["models"]}
    assert by_id["sd15"]["fit"] == "cpu"
    assert "CPU" in by_id["sd15"]["fit_reason_en"]
    assert by_id["sd15"]["cpu_capable"] is True
    assert by_id["sdxl"]["fit"] == "unsupported"
    assert result["primary"]["id"] == "sd15"
    none_ram = recommend_models(CATALOG, hw(0.0, 4.0, gpu=False))
    assert none_ram["primary"] is None
    assert {m["fit"] for m in none_ram["models"]} == {"unsupported"}


def test_recommend_models_disk_insufficient_excludes_everything():
    result = recommend_models(CATALOG, hw(8.0, 32.0, disk=3.0))
    assert result["primary"] is None
    for model in result["models"]:
        assert model["fit"] == "disk_insufficient"
        assert "Not enough disk space" in model["fit_reason_en"]


def test_recommend_models_disk_boundary_and_float_edges():
    sd15 = next(m for m in load_catalog()["models"] if m["id"] == "sd15")
    size_gb = sd15["size_bytes"] / 1_000_000_000
    exact = recommend_models(CATALOG, hw(8.0, 32.0, disk=size_gb + 2.0))
    fits = {m["id"]: m for m in exact["models"]}
    assert fits["sd15"]["fit"] != "disk_insufficient"
    short = recommend_models(CATALOG, hw(8.0, 32.0, disk=size_gb + 1.999))
    assert {m["id"]: m for m in short["models"]}["sd15"]["fit"] == "disk_insufficient"
    # 5.99 GB VRAM is below the 6 GB minimum for SDXL-class models.
    below = recommend_models(CATALOG, hw(5.99, 32.0))
    by_id = {m["id"]: m for m in below["models"]}
    assert by_id["animagine"]["fit"] == "unsupported"
    assert below["primary"]["id"] == "sd15"


def test_recommend_models_installed_and_ordering():
    result = recommend_models(CATALOG, hw(8.0, 24.0), installed_ids=["animagine"])
    by_id = {model["id"]: model for model in result["models"]}
    assert by_id["animagine"]["installed"] is True
    assert by_id["sd15"]["installed"] is False
    qualities = [model["quality"] for model in result["models"][1:]]
    assert qualities == sorted(qualities, reverse=True)


# ---------------------------------------------------------------------------
# Downloader
# ---------------------------------------------------------------------------


def tiny_model(
    *,
    content: bytes = b"tiny-weights",
    model_id: str = "tiny",
    name: str = "Tiny Model",
    filename: str = "tiny.safetensors",
    **overrides,
) -> dict:
    model = {
        "id": model_id,
        "name": name,
        "filename": filename,
        "repo": "example/tiny",
        "url": f"https://huggingface.co/example/tiny/resolve/main/{filename}",
        "mirror_url": f"https://hf-mirror.com/example/tiny/resolve/main/{filename}",
        "download_page": "https://huggingface.co/example/tiny",
        "size_bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "min_vram_gb": 4,
        "recommended_vram_gb": 8,
        "min_ram_gb": 8,
        "recommended_ram_gb": 12,
        "quality": 5,
        "workflow": "presets/workflows/sdxl_txt2img.json",
        "license": "MIT",
        "sample_width": 640,
        "sample_height": 480,
        "dest": "checkpoints",
        "cpu_capable": False,
    }
    model.update(overrides)
    return model


def wait_for_task(manager, model_id, timeout=10.0) -> dict:
    deadline = time.time() + timeout
    task = None
    while time.time() < deadline:
        task = manager.status(model_id)
        if task and task["state"] in {"done", "failed", "cancelled"}:
            return task
        time.sleep(0.02)
    raise AssertionError(f"download did not finish: {task}")


def make_manager(tmp_path, handler, **kwargs):
    return downloads_module.DownloadManager(
        tmp_path / "models",
        transport=httpx.MockTransport(handler),
        proxy_candidates=[],
        **kwargs,
    )


def test_download_success_writes_final_file_and_is_installed(tmp_path):
    content = b"weights" * 200
    model = tiny_model(content=content)

    def handler(request):
        assert request.url.host == "huggingface.co"
        assert request.headers.get("Range") is None
        return httpx.Response(200, content=content, headers={"Content-Length": str(len(content))})

    manager = make_manager(tmp_path, handler)
    final_path = tmp_path / "models" / "checkpoints" / "tiny.safetensors"
    assert manager.is_installed(model) is False
    started = manager.start(model)
    assert started["model_id"] == "tiny"
    task = wait_for_task(manager, "tiny")
    assert task["state"] == "done"
    assert task["bytes"] == len(content)
    assert task["percent"] == 100.0
    assert task["error"] == ""
    assert final_path.read_bytes() == content
    assert not final_path.with_name(final_path.name + ".part").exists()
    assert manager.is_installed(model) is True
    assert task["mirror"] == "Hugging Face"
    # Calling start again on a completed file returns done immediately without a request.
    fetched: list[str] = []

    def second_handler(request):
        fetched.append(str(request.url))
        return httpx.Response(500)

    model_path = tmp_path / "models"
    second = downloads_module.DownloadManager(
        model_path, transport=httpx.MockTransport(second_handler), proxy_candidates=[]
    )
    again = second.start(model)
    assert again["state"] == "done"
    assert fetched == []


def test_download_resumes_from_partial_with_range(tmp_path):
    content = bytes(range(100))
    model = tiny_model(content=content)
    part = tmp_path / "models" / "checkpoints" / "tiny.safetensors.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(content[:40])
    seen: dict[str, str | None] = {}

    def handler(request):
        seen["range"] = request.headers.get("Range")
        body = content[40:]
        return httpx.Response(
            206,
            content=body,
            headers={
                "Content-Range": f"bytes 40-{len(content) - 1}/{len(content)}",
                "Content-Length": str(len(body)),
            },
        )

    manager = make_manager(tmp_path, handler)
    manager.start(model)
    task = wait_for_task(manager, "tiny")
    assert seen["range"] == "bytes=40-"
    assert task["state"] == "done"
    assert (tmp_path / "models" / "checkpoints" / "tiny.safetensors").read_bytes() == content
    assert not part.exists()


def test_download_restarts_when_server_ignores_range(tmp_path):
    content = b"0123456789" * 10
    model = tiny_model(content=content)
    part = tmp_path / "models" / "checkpoints" / "tiny.safetensors.part"
    part.parent.mkdir(parents=True, exist_ok=True)
    part.write_bytes(content[:35])
    seen_range: list[str | None] = []

    def handler(request):
        seen_range.append(request.headers.get("Range"))
        return httpx.Response(200, content=content, headers={"Content-Length": str(len(content))})

    manager = make_manager(tmp_path, handler)
    manager.start(model)
    task = wait_for_task(manager, "tiny")
    assert seen_range == ["bytes=35-"]
    assert task["state"] == "done"
    assert (tmp_path / "models" / "checkpoints" / "tiny.safetensors").read_bytes() == content


def test_download_falls_back_to_mirror(tmp_path):
    content = b"mirror-weights" * 50
    model = tiny_model(content=content)
    hosts: list[str] = []

    def handler(request):
        hosts.append(request.url.host)
        if request.url.host == "huggingface.co":
            raise httpx.ConnectError("blocked", request=request)
        return httpx.Response(200, content=content, headers={"Content-Length": str(len(content))})

    manager = make_manager(tmp_path, handler)
    manager.start(model)
    task = wait_for_task(manager, "tiny")
    assert hosts == ["huggingface.co", "hf-mirror.com"]
    assert task["state"] == "done"
    assert task["mirror"] == "hf-mirror.com"
    assert (tmp_path / "models" / "checkpoints" / "tiny.safetensors").read_bytes() == content


def test_download_sha_mismatch_fails_and_leaves_no_file(tmp_path):
    content = b"corrupt"
    model = tiny_model(content=content, sha256="0" * 64)

    def handler(request):
        return httpx.Response(200, content=b"c0rrupt", headers={"Content-Length": "7"})

    manager = make_manager(tmp_path, handler)
    manager.start(model)
    task = wait_for_task(manager, "tiny")
    assert task["state"] == "failed"
    assert task["error_code"] == "sha_mismatch"
    assert "SHA-256 mismatch" in task["error"]
    final = tmp_path / "models" / "checkpoints" / "tiny.safetensors"
    assert not final.exists()
    assert not final.with_name(final.name + ".part").exists()


def test_download_size_mismatch_fails(tmp_path):
    content = b"short"
    model = tiny_model(content=content, size_bytes=len(content) + 10)

    def handler(request):
        return httpx.Response(200, content=content, headers={"Content-Length": str(len(content))})

    manager = make_manager(tmp_path, handler)
    manager.start(model)
    task = wait_for_task(manager, "tiny")
    assert task["state"] == "failed"
    assert task["error_code"] == "size_mismatch"
    assert not (tmp_path / "models" / "checkpoints" / "tiny.safetensors").exists()


class _SlowStream(httpx.SyncByteStream):
    def __init__(self, chunks: list[bytes], delay: float = 0.04):
        self._chunks = chunks
        self._delay = delay

    def __iter__(self):
        for chunk in self._chunks:
            time.sleep(self._delay)
            yield chunk


def test_download_cancel_keeps_partial_file(tmp_path):
    chunks = [b"x" * 4096 for _ in range(20)]
    content = b"".join(chunks)
    model = tiny_model(content=content)

    def handler(request):
        return httpx.Response(
            200,
            stream=_SlowStream(chunks),
            headers={"Content-Length": str(len(content))},
        )

    manager = make_manager(tmp_path, handler, chunk_size=1024)
    manager.start(model)
    part = tmp_path / "models" / "checkpoints" / "tiny.safetensors.part"
    deadline = time.time() + 5.0
    while time.time() < deadline:
        if part.is_file() and part.stat().st_size > 0:
            break
        time.sleep(0.01)
    assert part.is_file() and part.stat().st_size > 0
    cancelled = manager.cancel("tiny")
    assert cancelled is not None and cancelled["state"] == "cancelled"
    for _ in range(300):
        if "tiny" not in manager._threads:
            break
        time.sleep(0.02)
    assert part.is_file()
    assert 0 < part.stat().st_size <= len(content)
    assert not (tmp_path / "models" / "checkpoints" / "tiny.safetensors").exists()
    assert manager.status("tiny")["state"] == "cancelled"


def test_download_rejects_traversal_and_untrusted_urls(tmp_path):
    manager = make_manager(tmp_path, lambda request: httpx.Response(500))
    with pytest.raises(DownloadError) as caught:
        manager.start(tiny_model(filename="../evil.safetensors"))
    assert caught.value.code == "invalid_target"
    unsafe = tiny_model()
    unsafe["url"] = "https://evil.example/tiny.safetensors"
    with pytest.raises(DownloadError) as caught:
        manager.start(unsafe)
    assert caught.value.code == "invalid_model"
    plain = tiny_model()
    plain["url"] = "http://huggingface.co/example/tiny/resolve/main/tiny.safetensors"
    with pytest.raises(DownloadError) as caught:
        manager.start(plain)
    assert caught.value.code == "invalid_model"
    traversal_dest = tiny_model()
    traversal_dest["files"] = [
        {
            "filename": "tiny.safetensors",
            "url": traversal_dest["url"],
            "mirror_url": traversal_dest["mirror_url"],
            "size_bytes": traversal_dest["size_bytes"],
            "sha256": traversal_dest["sha256"],
            "dest": "../outside",
        }
    ]
    with pytest.raises(DownloadError) as caught:
        manager.start(traversal_dest)
    assert caught.value.code == "invalid_target"
    assert not (tmp_path / "outside").exists()


def test_download_rejects_insufficient_disk_space(tmp_path, monkeypatch):
    monkeypatch.setattr(downloads_module, "_disk_free_bytes", lambda path: 0)
    model = tiny_model()
    manager = make_manager(tmp_path, lambda request: httpx.Response(500))
    with pytest.raises(DownloadError) as caught:
        manager.start(model)
    assert caught.value.code == "disk_full"


def test_proxy_candidates_and_source_order(monkeypatch):
    monkeypatch.setattr(
        downloads_module,
        "_read_internet_settings",
        lambda: {
            "ProxyEnable": 1,
            "ProxyServer": "http://127.0.0.1:7890",
            "AutoConfigURL": "http://127.0.0.1:26561/pac",
        },
    )
    assert downloads_module.local_proxy_candidates() == [
        "http://127.0.0.1:7890",
        "http://127.0.0.1:26561",
    ]
    monkeypatch.setattr(downloads_module, "_read_internet_settings", lambda: {})
    assert downloads_module.local_proxy_candidates() == []
    files = catalog_module.model_files(tiny_model())
    sources = downloads_module.build_candidate_sources(
        files[0], ["http://127.0.0.1:7890", "http://127.0.0.1:26561"]
    )
    assert [source["url"] for source in sources[:3]] == [
        files[0]["url"],
        files[0]["mirror_url"],
        files[0]["url"],
    ]
    assert [source["proxy"] for source in sources[:3]] == [
        None,
        None,
        "http://127.0.0.1:7890",
    ]
    assert sources[1]["label"] == "hf-mirror.com"
    assert len(sources) == 6


def test_get_download_manager_is_a_thread_safe_singleton(tmp_path):
    root = tmp_path / "models"
    assert get_download_manager(root) is get_download_manager(root)


# ---------------------------------------------------------------------------
# ComfyUI discovery / probe / start
# ---------------------------------------------------------------------------


def test_candidate_dirs_include_env_and_extra(tmp_path, monkeypatch):
    monkeypatch.setenv("COMFYUI_DIR", str(tmp_path / "one"))
    monkeypatch.delenv("COMFYUI_PATH", raising=False)
    extra = tmp_path / "two"
    dirs = comfy_module._candidate_dirs([extra])
    assert tmp_path / "one" in dirs
    assert extra in dirs


def make_install(tmp_path, name="install", *, portable=True, checkpoints=()):
    root = tmp_path / name
    path = root / "ComfyUI"
    models_dir = path / "models"
    ckpt_dir = models_dir / "checkpoints"
    ckpt_dir.mkdir(parents=True, exist_ok=True)
    (path / "main.py").write_text("# comfy", encoding="utf-8")
    if portable:
        (root / "python_embeded").mkdir(exist_ok=True)
        py = root / "python_embeded" / "python.exe"
        py.write_bytes(b"")
        bat = root / "run_nvidia_gpu.bat"
        bat.write_text("", encoding="utf-8")
        python, launcher = str(py), str(bat)
    else:
        (path / ".venv" / "Scripts").mkdir(parents=True, exist_ok=True)
        py = path / ".venv" / "Scripts" / "python.exe"
        py.write_bytes(b"")
        python, launcher = str(py), None
    for filename, content in checkpoints:
        (ckpt_dir / filename).write_bytes(content)
    return {
        "path": str(path.resolve()),
        "root": str(root.resolve()),
        "models_dir": str(models_dir.resolve()),
        "checkpoints_dir": str(ckpt_dir.resolve()),
        "python": python,
        "launcher": launcher,
        "portable": portable,
    }


def test_find_comfyui_installs_orders_portable_first(tmp_path, monkeypatch):
    portable = make_install(tmp_path, "portable-root", portable=True)
    desktop = make_install(tmp_path, "desktop-root", portable=False)
    monkeypatch.setattr(
        comfy_module,
        "_candidate_dirs",
        lambda extra_paths=None: [
            Path(desktop["root"]),
            Path(portable["root"]),
            Path(portable["root"]),
        ],
    )
    installs = comfy_module.find_comfyui_installs()
    assert [install["path"] for install in installs] == [portable["path"], desktop["path"]]
    first, second = installs
    assert first["portable"] is True
    assert first["python"] == portable["python"]
    assert first["launcher"] == portable["launcher"]
    assert second["portable"] is False
    assert second["python"] == desktop["python"]
    assert second["launcher"] is None
    assert first["checkpoints_dir"] == portable["checkpoints_dir"]


def test_probe_comfyui_success():
    def handler(request):
        if request.url.path == "/system_stats":
            return httpx.Response(
                200,
                json={
                    "system": {
                        "comfyui_version": "0.50.0",
                        "ram_total": 32 * 1024**3,
                    },
                    "devices": [
                        {
                            "name": "cuda:0 RTX 4060",
                            "vram_total": 8 * 1024**3,
                            "vram_free": 4 * 1024**3,
                        }
                    ],
                },
            )
        if request.url.path == "/models/checkpoints":
            return httpx.Response(200, json=["a.safetensors", "b.safetensors"])
        raise AssertionError(request.url.path)

    result = comfy_module.probe_comfyui(
        "http://127.0.0.1:8188", transport=httpx.MockTransport(handler)
    )
    assert result["ok"] is True
    assert result["version"] == "0.50.0"
    assert result["ram_total_gb"] == 32.0
    assert result["devices"][0]["name"] == "cuda:0 RTX 4060"
    assert result["devices"][0]["vram_total_gb"] == 8.0
    assert result["devices"][0]["vram_free_gb"] == 4.0
    assert result["checkpoints"] == ["a.safetensors", "b.safetensors"]
    assert result["error"] == ""


def test_probe_comfyui_checkpoints_fallback_to_object_info():
    def handler(request):
        if request.url.path == "/system_stats":
            return httpx.Response(200, json={"system": {"comfyui_version": "1"}, "devices": []})
        if request.url.path == "/models/checkpoints":
            return httpx.Response(404)
        if request.url.path == "/object_info/CheckpointLoaderSimple":
            return httpx.Response(
                200,
                json={
                    "CheckpointLoaderSimple": {
                        "input": {"required": {"ckpt_name": [["a.safetensors", "b.safetensors"]]}}
                    }
                },
            )
        return httpx.Response(404)

    result = comfy_module.probe_comfyui(
        "http://127.0.0.1:8188", transport=httpx.MockTransport(handler)
    )
    assert result["ok"] is True
    assert result["checkpoints"] == ["a.safetensors", "b.safetensors"]


def test_probe_comfyui_reports_errors_without_raising():
    def connection(request):
        raise httpx.ConnectError("refused", request=request)

    def timeout(request):
        raise httpx.ReadTimeout("slow", request=request)

    def server_error(request):
        return httpx.Response(500)

    base = "http://127.0.0.1:8188"
    refused = comfy_module.probe_comfyui(base, transport=httpx.MockTransport(connection))
    assert refused["ok"] is False
    assert "Cannot connect" in refused["error"]
    slow = comfy_module.probe_comfyui(base, timeout=0.5, transport=httpx.MockTransport(timeout))
    assert slow["ok"] is False
    assert "did not respond within 0.5s" in slow["error"]
    broken = comfy_module.probe_comfyui(base, transport=httpx.MockTransport(server_error))
    assert broken["ok"] is False
    assert "HTTP 500" in broken["error"]


RUNNING_NONE = {
    "ok": False,
    "base_url": "http://127.0.0.1:8188",
    "version": "",
    "devices": [],
    "ram_total_gb": 0.0,
    "checkpoints": [],
    "error": "Cannot connect to ComfyUI at http://127.0.0.1:8188.",
}
RUNNING_OK = {
    "ok": True,
    "base_url": "http://127.0.0.1:8188",
    "version": "0.50.0",
    "devices": [],
    "ram_total_gb": 0.0,
    "checkpoints": ["tiny.safetensors"],
    "error": "",
}


class _FakeClock:
    def __init__(self):
        self.now = 100.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(float(seconds), 0.1)


class _FakeProcess:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


def test_start_comfyui_portable_uses_embedded_python(monkeypatch, tmp_path):
    install = make_install(tmp_path, "portable", portable=True)
    probes = iter([dict(RUNNING_NONE), dict(RUNNING_OK)])
    monkeypatch.setattr(
        comfy_module, "probe_comfyui", lambda base, timeout=1.0, **kw: next(probes, RUNNING_OK)
    )
    captured: dict = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return _FakeProcess()

    monkeypatch.setattr(comfy_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(comfy_module, "time", _FakeClock())
    result = comfy_module.start_comfyui(install, base_url="http://127.0.0.1:8199", timeout=5)
    assert result["ok"] is True
    assert result["started"] is True
    assert result["already_running"] is False
    command = captured["command"]
    assert command[:3] == [install["python"], "-s", "main.py"]
    if comfy_module.IS_WINDOWS:
        assert "--windows-standalone-build" in command
    port_index = command.index("--port")
    assert command[port_index + 1] == "8199"
    assert command[command.index("--listen") + 1] == "127.0.0.1"
    kwargs = captured["kwargs"]
    assert kwargs["cwd"] == install["path"]
    assert kwargs["stdin"] == subprocess.DEVNULL
    assert kwargs["stdout"] == subprocess.DEVNULL


def test_start_comfyui_desktop_uses_venv_python(monkeypatch, tmp_path):
    install = make_install(tmp_path, "desktop", portable=False)
    probes = iter([dict(RUNNING_NONE), dict(RUNNING_OK)])
    monkeypatch.setattr(
        comfy_module, "probe_comfyui", lambda base, timeout=1.0, **kw: next(probes, RUNNING_OK)
    )
    captured: dict = {}

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return _FakeProcess()

    monkeypatch.setattr(comfy_module.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(comfy_module, "time", _FakeClock())
    result = comfy_module.start_comfyui(install, timeout=5)
    assert result["ok"] is True
    command = captured["command"]
    assert command[:2] == [install["python"], "main.py"]
    assert "-s" not in command
    assert captured["kwargs"]["cwd"] == install["path"]


def test_start_comfyui_reports_already_running_without_spawning(monkeypatch, tmp_path):
    install = make_install(tmp_path, "running", portable=True)
    spawned: list = []
    monkeypatch.setattr(comfy_module, "probe_comfyui", lambda *a, **k: dict(RUNNING_OK))
    monkeypatch.setattr(
        comfy_module.subprocess, "Popen", lambda *a, **k: spawned.append(a) or _FakeProcess()
    )
    result = comfy_module.start_comfyui(install)
    assert result["ok"] is True
    assert result["already_running"] is True
    assert result["started"] is False
    assert spawned == []


def test_start_comfyui_refuses_remote_or_missing_install(monkeypatch, tmp_path):
    install = make_install(tmp_path, "remote", portable=True)
    monkeypatch.setattr(comfy_module, "probe_comfyui", lambda *a, **k: dict(RUNNING_NONE))
    remote = comfy_module.start_comfyui(install, base_url="http://192.168.1.50:8188")
    assert remote["ok"] is False
    assert "Only a local ComfyUI" in remote["detail"]
    missing = comfy_module.start_comfyui(None, timeout=2)
    assert missing["ok"] is False
    assert "No local ComfyUI installation" in missing["detail"]
    forged = dict(install)
    forged["python"] = str(tmp_path / "outside-python.exe")
    forged["launcher"] = None
    (tmp_path / "outside-python.exe").write_bytes(b"")
    monkeypatch.setattr(
        comfy_module.subprocess,
        "Popen",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not spawn")),
    )
    refused = comfy_module.start_comfyui(forged, timeout=2)
    assert refused["ok"] is False
    assert "no runnable python" in refused["detail"]


def test_start_comfyui_reports_early_exit(monkeypatch, tmp_path):
    install = make_install(tmp_path, "broken", portable=True)
    monkeypatch.setattr(
        comfy_module,
        "probe_comfyui",
        lambda *a, **k: {"ok": False, "error": "refused"},
    )
    monkeypatch.setattr(comfy_module.subprocess, "Popen", lambda *a, **k: _FakeProcess(code=1))
    monkeypatch.setattr(comfy_module, "time", _FakeClock())
    result = comfy_module.start_comfyui(install, timeout=30)
    assert result["ok"] is False
    assert result["started"] is False
    assert "exited early" in result["detail"]
    assert "refused" in result["detail"]


# ---------------------------------------------------------------------------
# Service facade
# ---------------------------------------------------------------------------


HW = {
    "platform": "Test",
    "cpu": "Test CPU",
    "cpu_threads": 8,
    "ram_gb": 32.0,
    "gpu_name": "Test GPU",
    "vram_gb": 8.0,
    "gpu_count": 1,
    "has_gpu": True,
    "disk_free_gb": 100.0,
    "disk_total_gb": 200.0,
    "models_dir": "",
}


def make_config(tmp_path, *, image=None, demo=False) -> StoryConfig:
    raw: dict = {
        "app": {"data_dir": str(tmp_path / "data")},
        "llm": {"provider": "demo", "model": "local-demo"},
        "image": image or {"provider": "none"},
    }
    if demo:
        raw["app"]["demo_mode"] = True
        raw["image"] = {"provider": "demo"}
    return StoryConfig.model_validate(raw)


def high_model():
    model = tiny_model(
        content=b"tiny-two",
        model_id="tiny2",
        name="Tiny Two",
        filename="tiny2.safetensors",
    )
    model.update(
        {
            "quality": 6,
            "min_vram_gb": 12,
            "recommended_vram_gb": 16,
            "min_ram_gb": 24,
            "recommended_ram_gb": 32,
        }
    )
    return model


def tiny_catalog(*extra):
    return {"schema": 1, "models": [tiny_model(), *extra]}


def patch_runtime(monkeypatch, *, running=None, hardware=None, process_paths=()):
    state = {"probes": 0}

    def fake_probe(*args, **kwargs):
        state["probes"] += 1
        return dict(running if running is not None else RUNNING_NONE)

    monkeypatch.setattr(service_module, "find_comfyui_installs", lambda *a, **k: [])
    monkeypatch.setattr(service_module, "probe_comfyui", fake_probe)
    monkeypatch.setattr(
        service_module, "running_comfyui_paths", lambda *a, **k: list(process_paths)
    )
    monkeypatch.setattr(
        service_module,
        "probe_hardware",
        lambda target=None: dict(hardware if hardware is not None else HW),
    )
    return state


def test_service_falls_back_to_data_dir_models_root(tmp_path, monkeypatch):
    patch_runtime(monkeypatch)
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    report = service.discover()
    assert report["active_install"] is None
    assert Path(report["models_root"]) == (Path(config.data_dir) / "models").resolve()
    assert report["configured"] == {
        "provider": "none",
        "base_url": "",
        "model": "",
        "workflow": "presets/workflows/sdxl_txt2img.json",
    }
    unreachable = LocalImageService(
        make_config(tmp_path),
        catalog={"schema": 1, "models": [high_model()]},
        installs=[],
    )
    with pytest.raises(ValueError) as caught:
        unreachable.setup()
    assert "No local image model is runnable" in str(caught.value)


def test_service_recommendations_use_install_models_root_and_mark_installed(tmp_path, monkeypatch):
    content = b"tiny-weights"
    install = make_install(
        tmp_path, "portable-install", portable=True, checkpoints=[("tiny.safetensors", content)]
    )
    patch_runtime(monkeypatch, process_paths=[install["path"]])
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(high_model()), installs=[install])
    report = service.recommendations()
    assert report["active_install"]["path"] == install["path"]
    assert report["models_root"] == install["models_dir"]
    by_id = {model["id"]: model for model in report["models"]}
    assert by_id["tiny"]["installed"] is True
    assert by_id["tiny"]["fit"] == "great"
    assert by_id["tiny"]["download_bytes"] == len(content)
    assert by_id["tiny2"]["installed"] is False
    assert by_id["tiny2"]["fit"] == "unsupported"
    assert report["primary"]["id"] == "tiny"
    assert report["recommended_id"] == "tiny"
    assert report["models"][0]["id"] == "tiny"
    assert report["hardware"]["vram_gb"] == 8.0


def test_service_scores_installs_by_running_process_and_checkpoints(tmp_path, monkeypatch):
    first = make_install(tmp_path, "first", portable=True)
    second = make_install(
        tmp_path,
        "second",
        portable=False,
        checkpoints=[("tiny.safetensors", b"tiny-weights")],
    )
    patch_runtime(monkeypatch, process_paths=[second["path"]])
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[first, second])
    report = service.recommendations()
    assert report["active_install"]["path"] == second["path"]
    by_id = {model["id"]: model for model in report["models"]}
    # Installed because the running ComfyUI server lists the checkpoint.
    assert by_id["tiny"]["installed"] is True


def test_service_uses_running_comfyui_hardware(tmp_path, monkeypatch):
    running = {
        **RUNNING_OK,
        "devices": [{"name": "cuda:0 RTX", "vram_total_gb": 12.0, "vram_free_gb": 11.0}],
        "ram_total_gb": 32.0,
        "checkpoints": [],
    }
    install = make_install(tmp_path, "desktop", portable=False)
    patch_runtime(monkeypatch, running=running)
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(high_model()), installs=[install])
    report = service.recommendations()
    assert report["hardware"]["vram_gb"] == 12.0
    assert report["hardware"]["gpu_name"] == HW["gpu_name"]
    assert report["hardware"]["has_gpu"] is True
    assert report["hardware"]["ram_gb"] == 32.0
    by_id = {model["id"]: model for model in report["models"]}
    assert by_id["tiny2"]["fit"] == "runs"
    assert report["primary"]["id"] == "tiny2"


def test_service_recommendations_accept_custom_models_root(tmp_path, monkeypatch):
    patch_runtime(monkeypatch)
    config = make_config(tmp_path)
    custom = tmp_path / "custom-models"
    (custom / "checkpoints").mkdir(parents=True)
    (custom / "checkpoints" / "tiny.safetensors").write_bytes(b"tiny-weights")
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    report = service.recommendations(models_root=custom)
    assert Path(report["models_root"]) == custom.resolve()
    by_id = {model["id"]: model for model in report["models"]}
    assert by_id["tiny"]["installed"] is True
    # Without an install, hardware is probed against the custom models root.
    others = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    assert Path(others.discover()["models_root"]) == (Path(config.data_dir) / "models").resolve()


def test_service_setup_updates_config_and_persists(tmp_path, monkeypatch):
    install = make_install(
        tmp_path, "portable", portable=True, checkpoints=[("tiny.safetensors", b"tiny-weights")]
    )
    patch_runtime(monkeypatch, running=RUNNING_OK, process_paths=[install["path"]])
    config = make_config(tmp_path)
    config.source_path = tmp_path / "config.toml"
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup("tiny", persist=True)
    assert result["ok"] is True
    assert result["started"] is False
    assert result["persisted"] is True
    assert result["model"]["id"] == "tiny"
    assert result["model"]["installed"] is True
    assert result["install"]["path"] == install["path"]
    assert result["base_url"] == "http://127.0.0.1:8188"
    assert result["config"] == {
        "provider": "comfyui",
        "base_url": "http://127.0.0.1:8188",
        "model": "tiny.safetensors",
        "workflow": "presets/workflows/sdxl_txt2img.json",
    }
    assert config.image.provider == "comfyui"
    assert config.image.model == "tiny.safetensors"
    assert config.image.workflow == "presets/workflows/sdxl_txt2img.json"
    assert config.image.auto_detect is True
    assert config.image.steps == 25
    assert config.image.cfg == 7.0
    saved = (tmp_path / "config.toml").read_text(encoding="utf-8")
    assert 'provider = "comfyui"' in saved
    assert 'model = "tiny.safetensors"' in saved
    assert 'workflow = "presets/workflows/sdxl_txt2img.json"' in saved


def test_service_setup_uses_primary_when_model_id_omitted(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    patch_runtime(monkeypatch, running=RUNNING_OK, process_paths=[install["path"]])
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup(persist=False)
    assert result["ok"] is True
    assert result["model"]["id"] == "tiny"
    assert config.image.model == "tiny.safetensors"
    assert result["persisted"] is False
    assert not (tmp_path / "config.toml").exists()


def test_service_setup_skips_persistence_in_demo_mode(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    patch_runtime(monkeypatch, running=RUNNING_OK, process_paths=[install["path"]])
    config = make_config(tmp_path, demo=True)
    assert config.app.demo_mode is True
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup("tiny", persist=True)
    assert result["ok"] is True
    assert result["persisted"] is False
    assert config.image.provider == "comfyui"
    assert config.image.model == "tiny.safetensors"
    assert config.source_path is None


def test_service_setup_launches_comfyui_when_unreachable(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    responses = [dict(RUNNING_NONE), dict(RUNNING_OK)]
    calls: dict = {}

    def fake_probe(base_url, timeout=1.0, **kwargs):
        return dict(responses.pop(0)) if responses else dict(RUNNING_OK)

    def fake_launch(target, **kwargs):
        calls["install"] = target
        calls["kwargs"] = kwargs
        return {
            "ok": True,
            "started": True,
            "already_running": False,
            "detail": "ComfyUI started.",
            "install": target,
        }

    monkeypatch.setattr(service_module, "probe_comfyui", fake_probe)
    monkeypatch.setattr(service_module, "running_comfyui_paths", lambda *a, **k: [install["path"]])
    monkeypatch.setattr(service_module, "probe_hardware", lambda target=None: dict(HW))
    monkeypatch.setattr(service_module, "launch_comfyui", fake_launch)
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup("tiny", start_comfyui=True, persist=False, timeout=12.0)
    assert result["ok"] is True
    assert result["started"] is True
    assert calls["install"]["path"] == install["path"]
    assert calls["kwargs"]["base_url"] == "http://127.0.0.1:8188"
    assert calls["kwargs"]["timeout"] == 12.0
    assert result["server"]["ok"] is True


def test_service_setup_fails_cleanly_without_comfyui(tmp_path, monkeypatch):
    patch_runtime(monkeypatch)
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    result = service.setup("tiny", start_comfyui=True, persist=False)
    assert result["ok"] is False
    assert "ComfyUI was not found" in result["message"]
    assert config.image.provider == "none"
    assert result["config"]["provider"] == "none"
    reachable = service.setup("tiny", start_comfyui=False, persist=False)
    assert reachable["ok"] is False
    assert "not reachable" in reachable["message"]


def test_service_setup_rejects_undiscovered_install_path(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    patch_runtime(monkeypatch, running=RUNNING_OK)
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup("tiny", install_path=tmp_path / "not-comfyui", persist=False)
    assert result["ok"] is False
    assert "not a detected ComfyUI installation" in result["message"]
    assert config.image.provider == "none"


def test_service_setup_accepts_explicit_base_url_and_existing_install(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    seen: list[str] = []

    def fake_probe(base_url, timeout=1.0, **kwargs):
        seen.append(base_url)
        return {**RUNNING_OK, "base_url": base_url}

    monkeypatch.setattr(service_module, "probe_comfyui", fake_probe)
    monkeypatch.setattr(service_module, "running_comfyui_paths", lambda *a, **k: [])
    monkeypatch.setattr(service_module, "probe_hardware", lambda target=None: dict(HW))
    config = make_config(
        tmp_path,
        image={
            "provider": "comfyui",
            "base_url": "http://127.0.0.1:8188",
            "model": "other.safetensors",
        },
    )
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.setup(
        "tiny", base_url="http://localhost:8190/", install_path=install["root"], persist=False
    )
    assert result["ok"] is True
    assert result["base_url"] == "http://localhost:8190"
    assert "http://localhost:8190" in seen


def test_service_start_comfyui_reuses_active_install(tmp_path, monkeypatch):
    install = make_install(tmp_path, "portable")
    patch_runtime(monkeypatch, running=RUNNING_OK, process_paths=[install["path"]])
    config = make_config(tmp_path)
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[install])
    result = service.start_comfyui()
    assert result["ok"] is True
    assert result["already_running"] is True
    assert result["install"]["path"] == install["path"]
    bad = service.start_comfyui(install_path=tmp_path / "nope")
    assert bad["ok"] is False
    assert "not a detected ComfyUI installation" in bad["detail"]


class FakeWorkflowProvider:
    def __init__(self, result):
        self.result = result

    async def health(self):
        return self.result


class FakeImageProvider:
    def __init__(self, results=None, error=None):
        self.results = results or []
        self.error = error
        self.requests: list[dict] = []

    async def generate(self, request):
        self.requests.append(request)
        if self.error:
            raise RuntimeError(self.error)
        return self.results


def _png_bytes(width: int = 64, height: int = 32) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", width, height) + b"\x00" * 16


def comfy_image_config() -> dict:
    return {
        "provider": "comfyui",
        "base_url": "http://127.0.0.1:8188",
        "model": "tiny.safetensors",
        "workflow": "presets/workflows/sdxl_txt2img.json",
    }


def test_service_check_all_steps_pass(tmp_path, monkeypatch):
    patch_runtime(monkeypatch, running=RUNNING_OK)
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeWorkflowProvider(
            {"ok": True, "provider": "comfyui", "bindings": {"positive": "6.text"}}
        ),
    )
    config = make_config(tmp_path, image=comfy_image_config())
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    result = service.check(test=False)
    assert result["ok"] is True
    assert result["installed"] is True
    assert result["test"] is None
    assert [step["id"] for step in result["steps"]] == ["config", "server", "workflow", "model"]
    assert all(step["ok"] for step in result["steps"])
    assert "tiny.safetensors" in result["steps"][0]["detail"]
    assert "0.50.0" in result["steps"][1]["detail"]
    assert "sdxl_txt2img.json" in result["steps"][2]["detail"]
    assert "tiny.safetensors" in result["steps"][3]["detail"]


def test_service_check_reports_each_failure(tmp_path, monkeypatch):
    patch_runtime(monkeypatch, running=RUNNING_NONE)
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeWorkflowProvider(
            {"ok": True, "bindings": {"positive": "6.text"}}
        ),
    )
    config = make_config(tmp_path, image=comfy_image_config())
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    result = service.check()
    steps = {step["id"]: step for step in result["steps"]}
    assert result["ok"] is False
    assert steps["config"]["ok"] is True
    assert steps["server"]["ok"] is False
    assert steps["model"]["ok"] is False
    assert "not reachable" in steps["model"]["detail"]

    disabled = make_config(tmp_path, image={"provider": "none"})
    disabled_service = LocalImageService(disabled, catalog=tiny_catalog(), installs=[])
    broken = disabled_service.check()
    broken_steps = {step["id"]: step for step in broken["steps"]}
    assert broken["ok"] is False
    assert broken_steps["config"]["ok"] is False
    assert "provider is 'none'" in broken_steps["config"]["detail"]
    assert broken_steps["workflow"]["ok"] is False
    assert "not 'comfyui'" in broken_steps["workflow"]["detail"]

    patch_runtime(monkeypatch, running={**RUNNING_OK, "checkpoints": []})
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeWorkflowProvider(
            {"ok": False, "detail": "Workflow file missing"}
        ),
    )
    workflow_fail = LocalImageService(config, catalog=tiny_catalog(), installs=[]).check()
    wf_steps = {step["id"]: step for step in workflow_fail["steps"]}
    assert wf_steps["workflow"]["ok"] is False
    assert "Workflow file missing" in wf_steps["workflow"]["detail"]
    assert wf_steps["model"]["ok"] is False
    assert "did not report any checkpoints" in wf_steps["model"]["detail"]

    patch_runtime(monkeypatch, running=RUNNING_OK)
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeWorkflowProvider({"ok": True, "bindings": {}}),
    )
    no_prompt = LocalImageService(config, catalog=tiny_catalog(), installs=[]).check()
    np_steps = {step["id"]: step for step in no_prompt["steps"]}
    assert np_steps["workflow"]["ok"] is False
    assert "No prompt node" in np_steps["workflow"]["detail"]


def test_service_check_with_test_generation(tmp_path, monkeypatch):
    patch_runtime(monkeypatch, running=RUNNING_OK)
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeWorkflowProvider(
            {"ok": True, "bindings": {"positive": "6.text"}}
        ),
    )
    config = make_config(tmp_path, image=comfy_image_config())
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    monkeypatch.setattr(
        service,
        "test_generation",
        lambda *a, **k: {
            "ok": True,
            "image_path": str(tmp_path / "data" / "images" / "x.png"),
            "seed": 1,
            "width": 64,
            "height": 64,
            "elapsed_seconds": 0.1,
            "error": "",
        },
    )
    passed = service.check(test=True)
    assert passed["ok"] is True
    test_step = next(step for step in passed["steps"] if step["id"] == "test")
    assert test_step["ok"] is True
    assert "x.png" in test_step["detail"]
    assert passed["test"]["ok"] is True

    monkeypatch.setattr(service, "test_generation", lambda *a, **k: {"ok": False, "error": "boom"})
    failed = service.check(test=True)
    assert failed["ok"] is False
    test_step = next(step for step in failed["steps"] if step["id"] == "test")
    assert test_step["ok"] is False
    assert "boom" in test_step["detail"]


def test_service_test_generation_writes_png_and_passes_request(tmp_path, monkeypatch):
    provider = FakeImageProvider(
        results=[
            {
                "filename": "out.png",
                "content": base64.b64encode(_png_bytes(64, 32)).decode(),
                "seed": 4242,
                "model": "tiny.safetensors",
            }
        ]
    )
    monkeypatch.setattr(service_module, "create_image", lambda image, config: provider)
    config = make_config(tmp_path, image=comfy_image_config())
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    result = service.test_generation()
    assert result["ok"] is True
    assert result["seed"] == 4242
    assert result["width"] == 64
    assert result["height"] == 32
    assert result["prompt"] == service_module.DEFAULT_TEST_PROMPT
    assert result["error"] == ""
    path = Path(result["image_path"])
    assert path.is_file()
    assert path.read_bytes() == _png_bytes(64, 32)
    assert path.parent == Path(config.data_dir) / "images"
    assert path.name.startswith("localgen-test-") and path.suffix == ".png"
    request = provider.requests[0]
    assert request["positive"] == service_module.DEFAULT_TEST_PROMPT
    assert request["negative"] == service_module.DEFAULT_TEST_NEGATIVE
    assert request["seed"] == 20260101
    assert request["width"] == 640
    assert request["height"] == 480
    assert "steps" not in request and "cfg" not in request and "sampler" not in request


def test_service_test_generation_errors_are_returned_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: FakeImageProvider(error="GPU exploded"),
    )
    config = make_config(tmp_path, image=comfy_image_config())
    service = LocalImageService(config, catalog=tiny_catalog(), installs=[])
    failed = service.test_generation()
    assert failed["ok"] is False
    assert "GPU exploded" in failed["error"]
    assert failed["image_path"] == ""
    assert failed["elapsed_seconds"] >= 0.0

    monkeypatch.setattr(
        service_module,
        "create_image",
        lambda image, config: (_ for _ in ()).throw(AssertionError("must not be called")),
    )
    disabled = LocalImageService(
        make_config(tmp_path, image={"provider": "none"}), catalog=tiny_catalog(), installs=[]
    )
    skipped = disabled.test_generation()
    assert skipped["ok"] is False
    assert "ComfyUI" in skipped["error"]

    config_unknown = make_config(
        tmp_path,
        image={**comfy_image_config(), "model": "unknown.safetensors"},
    )
    provider = FakeImageProvider(
        results=[
            {
                "filename": "out.png",
                "content": base64.b64encode(_png_bytes(8, 8)).decode(),
                "seed": 1,
                "model": "unknown.safetensors",
            }
        ]
    )
    monkeypatch.setattr(service_module, "create_image", lambda image, config: provider)
    unknown_service = LocalImageService(config_unknown, catalog=tiny_catalog(), installs=[])
    fallback = unknown_service.test_generation(prompt="custom prompt", seed=7)
    assert fallback["ok"] is True
    assert provider.requests[0]["width"] == 1024
    assert provider.requests[0]["height"] == 1024
    assert provider.requests[0]["positive"] == "custom prompt"
    assert provider.requests[0]["seed"] == 7


class FakeManager:
    def __init__(self):
        self.tasks: dict[str, dict] = {}
        self.started: list[tuple[str, str]] = []

    def start(self, model, *, target_root=None):
        self.started.append((model["id"], str(target_root)))
        task = {
            "model_id": model["id"],
            "name": model["name"],
            "state": "done",
            "bytes": 1,
            "total": 1,
            "percent": 100.0,
            "speed_bps": 0.0,
            "eta_seconds": 0.0,
            "file": "",
            "mirror": "",
            "error": "",
            "started_at": 1.0,
            "updated_at": 2.0,
        }
        self.tasks[model["id"]] = task
        return dict(task)

    def status(self, model_id):
        task = self.tasks.get(model_id)
        return dict(task) if task is not None else None

    def list(self):
        return [dict(task) for task in self.tasks.values()]

    def cancel(self, model_id):
        task = self.tasks.get(model_id)
        if task is None:
            return None
        task = {**task, "state": "cancelled"}
        self.tasks[model_id] = task
        return dict(task)


def test_service_download_facade(tmp_path, monkeypatch):
    patch_runtime(monkeypatch)
    config = make_config(tmp_path)
    catalog = tiny_catalog()
    manager = FakeManager()
    monkeypatch.setattr(service_module, "get_download_manager", lambda root: manager)
    monkeypatch.setattr(service_module, "registered_download_managers", lambda: [manager])
    service = LocalImageService(
        config, catalog=catalog, models_root=tmp_path / "models", installs=[]
    )

    chosen = tmp_path / "chosen-models"
    started = service.start_download("tiny", target_root=chosen)
    assert started["state"] == "done"
    assert manager.started[0] == ("tiny", str(chosen.resolve()))

    second = service.start_download("tiny")
    assert second["model_id"] == "tiny"
    assert manager.started[1] == ("tiny", str((tmp_path / "models").resolve()))

    assert service.download_status("tiny")["state"] == "done"
    tasks = service.downloads()
    assert len(tasks) == 1 and tasks[0]["model_id"] == "tiny"
    cancelled = service.cancel_download("tiny")
    assert cancelled["state"] == "cancelled"
    assert service.cancel_download("tiny")["state"] == "cancelled"

    with pytest.raises(ValueError) as caught:
        service.start_download("nope")
    assert "Unknown model id" in str(caught.value)
    with pytest.raises(ValueError):
        service.download_status("nope")
    with pytest.raises(ValueError):
        service.cancel_download("nope")

    empty = FakeManager()
    monkeypatch.setattr(service_module, "registered_download_managers", lambda: [empty])
    assert service.download_status("tiny") is None
    assert service.cancel_download("tiny") is None
    assert service.downloads() == []


def test_localgen_import_does_not_pull_web_framework():
    code = (
        "import sys\n"
        "import storyloom.localgen\n"
        "bad = [name for name in ('fastapi', 'starlette', 'uvicorn') if name in sys.modules]\n"
        "assert not bad, bad\n"
        "print('ok')\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    completed = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        timeout=90,
        env=env,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ok"
