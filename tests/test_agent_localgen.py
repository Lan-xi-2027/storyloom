"""Agent tools for local image deployment (inspect / download / setup / test)."""

from __future__ import annotations

import asyncio
import copy
from typing import Any

import pytest

from storyloom.db import Database
from storyloom.demo import seed_demo
from storyloom.providers.base import ChatResult, ToolCall
from storyloom.providers.llm.demo import DemoLLMProvider
from storyloom.services import agent as agent_module
from storyloom.services.agent import (
    SYSTEM_PROMPT,
    TOOL_CHANGED_DOMAINS,
    TOOL_SCHEMAS,
    AgentService,
    AgentToolbox,
)
from tests.test_bootstrap import demo_config

LOCALGEN_TOOLS = {
    "inspect_local_image_environment",
    "download_local_image_model",
    "setup_local_image_backend",
    "test_local_image_generation",
}


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def database(tmp_path):
    config = demo_config(tmp_path)
    db = Database(config.data_dir)
    db.initialize()
    seed_demo(db)
    return config, db


def run_tool(toolbox, name, arguments):
    return asyncio.run(toolbox.execute(name, arguments))


def models_entry(*, installed: bool = True) -> list[dict[str, Any]]:
    return [
        {
            "id": "animagine",
            "name": "Animagine XL 4.0 Opt (anime)",
            "filename": "animagine-xl-4.0-opt.safetensors",
            "workflow": "presets/workflows/sdxl_txt2img.json",
            "fit": "great",
            "installed": installed,
            "recommended": True,
            "download_bytes": 6938350040,
            "min_vram_gb": 6,
            "min_ram_gb": 16,
            "fit_reason_en": "Runs comfortably in 8 GB VRAM",
            "quality": 3,
        },
        {
            "id": "flux-dev",
            "name": "FLUX.1 dev FP8 (non-commercial)",
            "filename": "flux1-dev-fp8.safetensors",
            "workflow": "presets/workflows/flux_dev_txt2img.json",
            "fit": "unsupported",
            "installed": False,
            "recommended": False,
            "download_bytes": 17246524772,
            "min_vram_gb": 16,
            "min_ram_gb": 32,
            "fit_reason_en": "Requires 16 GB VRAM (you have 8 GB)",
            "quality": 6,
        },
    ]


def make_report(
    *, installed: bool = True, running: bool = True, primary: bool = True
) -> dict[str, Any]:
    models = models_entry(installed=installed)
    return {
        "hardware": {
            "platform": "Windows-11",
            "cpu": "13th Gen Intel(R) Core(TM) i5-13500H",
            "cpu_threads": 16,
            "ram_gb": 32.0,
            "gpu_name": "NVIDIA GeForce RTX 4060 Laptop GPU",
            "vram_gb": 8.0,
            "has_gpu": True,
            "disk_free_gb": 236.6,
        },
        "installs": [{"path": "G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI"}],
        "active_install": {"path": "G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI"},
        "running": {
            "ok": running,
            "base_url": "http://127.0.0.1:8188",
            "version": "0.50.0" if running else "",
            "checkpoints": ["animagine-xl-4.0-opt.safetensors"] if running else [],
            "error": "" if running else "Cannot connect to ComfyUI at http://127.0.0.1:8188.",
        },
        "models_root": "G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI\\models",
        "configured": {
            "provider": "comfyui",
            "base_url": "http://127.0.0.1:8188",
            "model": "animagine-xl-4.0-opt.safetensors",
            "workflow": "presets/workflows/sdxl_txt2img.json",
        },
        "models": models,
        "primary": models[0] if primary else None,
        "recommended_id": "animagine" if primary else None,
    }


def download_task(state: str = "running", **overrides) -> dict[str, Any]:
    task = {
        "model_id": "animagine",
        "name": "Animagine XL 4.0 Opt (anime)",
        "state": state,
        "bytes": 1000,
        "total": 6938350040,
        "percent": 12.5,
        "speed_bps": 2048000.0,
        "eta_seconds": 3200.0,
        "file": (
            "G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI\\models\\checkpoints\\x.safetensors"
        ),
        "mirror": "Hugging Face",
        "error": "",
        "started_at": 1.0,
        "updated_at": 2.0,
    }
    task.update(overrides)
    return task


def setup_result_fixture(*, ok: bool = True, message: str = "ComfyUI is configured.") -> dict:
    report = make_report()
    return {
        "ok": ok,
        "message": message,
        "model": report["models"][0],
        "install": report["active_install"],
        "base_url": "http://127.0.0.1:8188",
        "started": True,
        "server": {"ok": True, "version": "0.50.0"},
        "persisted": ok,
        "config": report["configured"],
    }


def generation_result_fixture(*, ok: bool = True) -> dict:
    return {
        "ok": ok,
        "image_path": "C:/data/images/localgen-test-x.png" if ok else "",
        "seed": 20260101,
        "width": 1024,
        "height": 1024,
        "elapsed_seconds": 2.4,
        "prompt": "A quiet writing desk",
        "error": "" if ok else "boom",
    }


INSTANCES: list[Any] = []


class FakeLocalImageService:
    """Records every call and returns scripted results."""

    def __init__(self, config, **scripted):
        self.config = config
        self.calls: list[tuple[str, Any]] = []
        self.report = scripted.get("report") or make_report()
        self.download_result = scripted.get("download_result", download_task())
        self.download_error = scripted.get("download_error")
        self.status_result = scripted.get("status_result", download_task("done"))
        self.cancel_result = scripted.get("cancel_result", download_task("cancelled"))
        self.setup_result = scripted.get("setup_result", setup_result_fixture())
        self.test_result = scripted.get("test_result", generation_result_fixture())
        self.check_result = scripted.get("check_result")
        INSTANCES.append(self)

    def recommendations(self, models_root=None):
        self.calls.append(("recommendations", models_root))
        return copy.deepcopy(self.report)

    def start_download(self, model_id, *, target_root=None):
        self.calls.append(("start_download", model_id, target_root))
        if self.download_error:
            raise self.download_error
        return copy.deepcopy(self.download_result)

    def download_status(self, model_id):
        self.calls.append(("download_status", model_id))
        if self.status_result is None:
            return None
        return copy.deepcopy(self.status_result)

    def cancel_download(self, model_id):
        self.calls.append(("cancel_download", model_id))
        if self.cancel_result is None:
            return None
        return copy.deepcopy(self.cancel_result)

    def setup(self, model_id=None, **kwargs):
        self.calls.append(("setup", model_id, kwargs))
        return copy.deepcopy(self.setup_result)

    def test_generation(self, *args, **kwargs):
        self.calls.append(("test_generation",))
        return copy.deepcopy(self.test_result)

    def check(self, *, test=False, model_id=None):
        self.calls.append(("check", test, model_id))
        if self.check_result is not None:
            return copy.deepcopy(self.check_result)
        return {
            "ok": True,
            "steps": [
                {"id": "config", "ok": True, "detail": "animagine @ http://127.0.0.1:8188"},
                {"id": "server", "ok": True, "detail": "ComfyUI 0.50.0 at http://127.0.0.1:8188"},
                {"id": "workflow", "ok": True, "detail": "Workflow loaded: sdxl_txt2img.json"},
                {
                    "id": "model",
                    "ok": True,
                    "detail": "Checkpoint is available: animagine-xl-4.0-opt.safetensors",
                },
                {"id": "test", "ok": True, "detail": "C:/data/images/x.png"},
            ],
            "server": {"ok": True},
            "installed": True,
            "test": copy.deepcopy(self.test_result),
        }


@pytest.fixture
def fake_service(monkeypatch):
    INSTANCES.clear()
    scripted: dict[str, Any] = {}

    def factory(config):
        return FakeLocalImageService(config, **scripted)

    monkeypatch.setattr(agent_module, "LocalImageService", factory)
    return scripted


def make_toolbox(tmp_path):
    config, db = database(tmp_path)
    return AgentToolbox(db, config, DemoLLMProvider())


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def test_localgen_tools_are_registered_and_prompted():
    schemas = {schema["function"]["name"]: schema["function"] for schema in TOOL_SCHEMAS}
    assert LOCALGEN_TOOLS.issubset(schemas)
    assert schemas["download_local_image_model"]["parameters"]["required"] == ["model_id"]
    action = schemas["download_local_image_model"]["parameters"]["properties"]["action"]
    assert action["enum"] == ["start", "status", "cancel"]
    setup_props = schemas["setup_local_image_backend"]["parameters"]["properties"]
    assert setup_props["start_comfyui"]["type"] == "boolean"
    assert setup_props["test_generate"]["type"] == "boolean"
    assert TOOL_CHANGED_DOMAINS["download_local_image_model"] == "localgen"
    assert TOOL_CHANGED_DOMAINS["setup_local_image_backend"] == "localgen"
    for hint in sorted(LOCALGEN_TOOLS):
        assert hint in SYSTEM_PROMPT
    assert "Local image deployment" in SYSTEM_PROMPT
    assert "never block" in SYSTEM_PROMPT


# ---------------------------------------------------------------------------
# inspect_local_image_environment
# ---------------------------------------------------------------------------


def test_inspect_reports_hardware_recommendation_and_comfyui(tmp_path, fake_service):
    fake_service["report"] = make_report()
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "inspect_local_image_environment", {})
    hardware = result["hardware"]
    assert hardware["gpu_name"] == "NVIDIA GeForce RTX 4060 Laptop GPU"
    assert hardware["vram_gb"] == 8.0
    assert hardware["ram_gb"] == 32.0
    assert hardware["disk_free_gb"] == 236.6
    assert hardware["cpu_threads"] == 16
    assert result["recommended"] == {
        "id": "animagine",
        "name": "Animagine XL 4.0 Opt (anime)",
        "fit": "great",
        "installed": True,
        "download_gb": 6.9,
    }
    by_id = {model["id"]: model for model in result["models"]}
    assert by_id["animagine"]["installed"] is True
    assert by_id["animagine"]["recommended"] is True
    assert by_id["animagine"]["fit"] == "great"
    assert by_id["flux-dev"]["fit"] == "unsupported"
    assert by_id["flux-dev"]["installed"] is False
    assert by_id["flux-dev"]["reason"] == "Requires 16 GB VRAM (you have 8 GB)"
    assert by_id["flux-dev"]["download_gb"] == 17.2
    assert result["installed_models"] == ["animagine"]
    comfyui = result["comfyui"]
    assert comfyui["installs"] == ["G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI"]
    assert comfyui["active_install"] == "G:\\ComfyUI\\ComfyUI_windows_portable\\ComfyUI"
    assert comfyui["running"] is True
    assert comfyui["version"] == "0.50.0"
    assert comfyui["checkpoints"] == ["animagine-xl-4.0-opt.safetensors"]
    assert result["image_config"]["provider"] == "comfyui"
    assert result["models_root"].endswith("models")


def test_inspect_handles_nothing_installed_and_offline(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=False, running=False, primary=False)
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "inspect_local_image_environment", {})
    assert result["recommended"] is None
    assert result["installed_models"] == []
    assert result["comfyui"]["running"] is False
    assert result["comfyui"]["error"]
    assert all(model["installed"] is False for model in result["models"])


# ---------------------------------------------------------------------------
# download_local_image_model
# ---------------------------------------------------------------------------


def test_download_start_status_and_cancel(tmp_path, fake_service):
    fake_service["download_result"] = download_task("running")
    toolbox = make_toolbox(tmp_path)
    started = run_tool(
        toolbox, "download_local_image_model", {"model_id": "animagine", "action": "start"}
    )
    service = INSTANCES[-1]
    assert service.calls[0] == ("start_download", "animagine", None)
    assert started["state"] == "running"
    assert started["model_id"] == "animagine"
    assert started["percent"] == 12.5
    assert started["bytes"] == 1000
    assert started["total"] == 6938350040
    assert started["speed_bps"] == 2048000.0
    assert started["eta_seconds"] == 3200.0
    assert "background" in started["message"]
    assert started["manual_url"] == (
        "https://huggingface.co/cagliostrolab/animagine-xl-4.0/resolve/main/"
        "animagine-xl-4.0-opt.safetensors"
    )
    assert started["download_page"] == "https://huggingface.co/cagliostrolab/animagine-xl-4.0"

    default_action = run_tool(toolbox, "download_local_image_model", {"model_id": "animagine"})
    assert default_action["state"] == "running"
    assert INSTANCES[-1].calls == [("start_download", "animagine", None)]

    fake_service["status_result"] = download_task("done", bytes=6938350040, percent=100.0)
    status = run_tool(
        toolbox, "download_local_image_model", {"model_id": "animagine", "action": "status"}
    )
    assert INSTANCES[-1].calls == [("download_status", "animagine")]
    assert status["state"] == "done"
    assert "Download complete" in status["message"]

    fake_service["cancel_result"] = download_task("cancelled")
    cancelled = run_tool(
        toolbox, "download_local_image_model", {"model_id": "animagine", "action": "cancel"}
    )
    assert INSTANCES[-1].calls == [("cancel_download", "animagine")]
    assert cancelled["state"] == "cancelled"
    assert "partial file is kept" in cancelled["message"]


def test_download_status_and_cancel_when_no_task(tmp_path, fake_service):
    fake_service["status_result"] = None
    fake_service["cancel_result"] = None
    toolbox = make_toolbox(tmp_path)
    missing = run_tool(
        toolbox, "download_local_image_model", {"model_id": "animagine", "action": "status"}
    )
    assert missing == {
        "model_id": "animagine",
        "state": "not_started",
        "message": "No download has been started for model 'animagine'. "
        "Use action='start' to begin.",
    }
    nothing = run_tool(
        toolbox, "download_local_image_model", {"model_id": "animagine", "action": "cancel"}
    )
    assert nothing["state"] == "not_started"
    assert "No active download to cancel" in nothing["message"]


def test_download_failure_keeps_manual_link(tmp_path, fake_service):
    fake_service["download_result"] = download_task(
        "failed", error="Hugging Face: Cannot connect; hf-mirror.com: Cannot connect", percent=0.0
    )
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "download_local_image_model", {"model_id": "animagine"})
    assert result["state"] == "failed"
    assert "Cannot connect" in result["error"]
    assert "manual download page/link" in result["message"]
    assert result["manual_url"].startswith("https://huggingface.co/")
    assert result["download_page"]


def test_download_validates_arguments_and_surfaces_service_errors(tmp_path, fake_service):
    toolbox = make_toolbox(tmp_path)
    with pytest.raises(ValueError) as caught:
        run_tool(toolbox, "download_local_image_model", {})
    assert "model_id" in str(caught.value)
    with pytest.raises(ValueError) as caught:
        run_tool(
            toolbox, "download_local_image_model", {"model_id": "animagine", "action": "pause"}
        )
    assert "action" in str(caught.value)
    with pytest.raises(ValueError) as caught:
        run_tool(toolbox, "download_local_image_model", {"model_id": 123})
    assert "model_id" in str(caught.value)

    fake_service["download_error"] = ValueError(
        "Unknown model id 'nope'. Available models: animagine, flux-dev"
    )
    with pytest.raises(ValueError) as caught:
        run_tool(toolbox, "download_local_image_model", {"model_id": "nope"})
    assert "Unknown model id" in str(caught.value)

    fake_service["download_error"] = RuntimeError("Not enough disk space")
    with pytest.raises(RuntimeError):
        run_tool(toolbox, "download_local_image_model", {"model_id": "animagine"})


# ---------------------------------------------------------------------------
# setup_local_image_backend
# ---------------------------------------------------------------------------


def test_setup_requires_installed_model_before_touching_config(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=False)
    toolbox = make_toolbox(tmp_path)
    result = run_tool(
        toolbox,
        "setup_local_image_backend",
        {"model_id": "animagine", "start_comfyui": True, "test_generate": True},
    )
    service = INSTANCES[-1]
    assert result["ok"] is False
    assert result["state"] == "not_installed"
    assert "not installed yet" in result["error"]
    assert "download_local_image_model" in result["error"]
    assert all(call[0] != "setup" for call in service.calls)
    assert all(call[0] != "test_generation" for call in service.calls)


def test_setup_configures_backend_and_optionally_tests(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=True)
    fake_service["setup_result"] = setup_result_fixture()
    fake_service["test_result"] = generation_result_fixture()
    toolbox = make_toolbox(tmp_path)
    result = run_tool(
        toolbox,
        "setup_local_image_backend",
        {"model_id": "animagine", "start_comfyui": False, "test_generate": True},
    )
    service = INSTANCES[-1]
    setup_calls = [call for call in service.calls if call[0] == "setup"]
    assert setup_calls == [("setup", "animagine", {"start_comfyui": False, "persist": True})]
    assert any(call[0] == "test_generation" for call in service.calls)
    assert result["ok"] is True
    assert result["model_id"] == "animagine"
    assert result["base_url"] == "http://127.0.0.1:8188"
    assert result["started"] is True
    assert result["persisted"] is True
    assert result["config"]["provider"] == "comfyui"
    assert result["model"]["id"] == "animagine"
    assert result["model"]["filename"] == "animagine-xl-4.0-opt.safetensors"
    assert result["model"]["workflow"] == "presets/workflows/sdxl_txt2img.json"
    assert result["test"]["ok"] is True
    assert result["test"]["image_path"] == "C:/data/images/localgen-test-x.png"
    assert result["test"]["width"] == 1024
    assert result["test"]["elapsed_seconds"] == 2.4


def test_setup_defaults_to_primary_and_can_skip_test(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=True)
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "setup_local_image_backend", {})
    service = INSTANCES[-1]
    setup_calls = [call for call in service.calls if call[0] == "setup"]
    assert setup_calls == [("setup", "animagine", {"start_comfyui": True, "persist": True})]
    assert not any(call[0] == "test_generation" for call in service.calls)
    assert result["ok"] is True
    assert "test" not in result


def test_setup_parses_string_booleans_and_rejects_bad_ones(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=True)
    toolbox = make_toolbox(tmp_path)
    run_tool(
        toolbox,
        "setup_local_image_backend",
        {"model_id": "animagine", "start_comfyui": "false", "test_generate": "true"},
    )
    service = INSTANCES[-1]
    setup_calls = [call for call in service.calls if call[0] == "setup"]
    assert setup_calls == [("setup", "animagine", {"start_comfyui": False, "persist": True})]
    assert any(call[0] == "test_generation" for call in service.calls)
    with pytest.raises(ValueError) as caught:
        run_tool(
            toolbox,
            "setup_local_image_backend",
            {"model_id": "animagine", "start_comfyui": "maybe"},
        )
    assert "must be a boolean" in str(caught.value)


def test_setup_failure_is_reported_without_testing(tmp_path, fake_service):
    fake_service["report"] = make_report(installed=True)
    fake_service["setup_result"] = setup_result_fixture(
        ok=False, message="ComfyUI was not found on this computer."
    )
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "setup_local_image_backend", {"test_generate": True})
    service = INSTANCES[-1]
    assert result["ok"] is False
    assert result["error"] == "ComfyUI was not found on this computer."
    assert result["persisted"] is False
    assert not any(call[0] == "test_generation" for call in service.calls)


def test_setup_validates_model_and_primary(tmp_path, fake_service):
    toolbox = make_toolbox(tmp_path)
    with pytest.raises(ValueError) as caught:
        run_tool(toolbox, "setup_local_image_backend", {"model_id": "missing"})
    assert "Unknown model id 'missing'" in str(caught.value)

    fake_service["report"] = make_report(installed=True, primary=False)
    toolbox = make_toolbox(tmp_path)
    with pytest.raises(ValueError) as caught:
        run_tool(toolbox, "setup_local_image_backend", {})
    assert "No local image model is runnable" in str(caught.value)


# ---------------------------------------------------------------------------
# test_local_image_generation
# ---------------------------------------------------------------------------


def test_test_generation_tool_returns_steps_and_image(tmp_path, fake_service):
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "test_local_image_generation", {})
    service = INSTANCES[-1]
    assert ("check", True, None) in service.calls
    assert result["ok"] is True
    assert [step["id"] for step in result["steps"]] == [
        "config",
        "server",
        "workflow",
        "model",
        "test",
    ]
    assert all(step["ok"] for step in result["steps"])
    assert result["image_path"] == "C:/data/images/localgen-test-x.png"
    assert result["seed"] == 20260101
    assert result["width"] == 1024
    assert result["height"] == 1024
    assert result["elapsed_seconds"] == 2.4
    assert result["error"] == ""
    assert result["config"]["provider"] == "demo"


def test_test_generation_tool_reports_failure_details(tmp_path, fake_service):
    fake_service["check_result"] = {
        "ok": False,
        "steps": [
            {"id": "config", "ok": True, "detail": "ok"},
            {"id": "server", "ok": False, "detail": "Cannot connect to ComfyUI"},
            {"id": "test", "ok": False, "detail": "boom"},
        ],
        "server": {"ok": False},
        "installed": False,
        "test": {"ok": False, "error": "boom", "image_path": ""},
    }
    toolbox = make_toolbox(tmp_path)
    result = run_tool(toolbox, "test_local_image_generation", {})
    assert result["ok"] is False
    assert result["steps"][1]["ok"] is False
    assert "Cannot connect" in result["steps"][1]["detail"]
    assert result["error"] == "boom"
    assert result["image_path"] == ""


# ---------------------------------------------------------------------------
# Agent streaming integration
# ---------------------------------------------------------------------------


class ScriptedProvider(DemoLLMProvider):
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen: list[list[dict]] = []

    async def chat_tools(self, messages, tools):
        self.seen.append(list(messages))
        if not self.replies:
            return ChatResult(content="finished")
        reply = self.replies.pop(0)
        return reply(messages) if callable(reply) else reply


async def run_events(service, session_id, content):
    return [event async for event in service.stream_reply(session_id, content)]


def test_agent_stream_marks_localgen_domain_after_download_tool(tmp_path, fake_service):
    config, db = database(tmp_path)
    provider = ScriptedProvider(
        [
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="d1",
                        name="download_local_image_model",
                        arguments={"model_id": "animagine"},
                    )
                ]
            ),
            ChatResult(content="已开始下载。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "下载动漫模型"))
    results = {event["id"]: event for event in events if event["type"] == "tool_result"}
    assert results["d1"]["ok"] is True
    assert results["d1"]["changed"] == "localgen"
    assert results["d1"]["result"]["state"] == "running"
    assert "manual_url" in results["d1"]["result"]


def test_agent_stream_does_not_mark_domain_when_tool_fails(tmp_path, fake_service):
    config, db = database(tmp_path)
    fake_service["download_error"] = ValueError(
        "Unknown model id 'nope'. Available models: animagine, flux-dev"
    )
    provider = ScriptedProvider(
        [
            ChatResult(
                tool_calls=[
                    ToolCall(
                        id="d2",
                        name="download_local_image_model",
                        arguments={"model_id": "nope"},
                    )
                ]
            ),
            ChatResult(content="没有这个模型。"),
        ]
    )
    service = AgentService(db, config, provider=provider)
    session = service.create_session()
    events = asyncio.run(run_events(service, session["id"], "下载不存在的模型"))
    results = {event["id"]: event for event in events if event["type"] == "tool_result"}
    assert results["d2"]["ok"] is False
    assert "changed" not in results["d2"]
    assert "Unknown model id" in results["d2"]["result"]["error"]
