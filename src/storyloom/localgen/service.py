"""Synchronous facade for local image generation deployment."""

from __future__ import annotations

import asyncio
import base64
import binascii
import concurrent.futures
import os
import time
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from storyloom.config import StoryConfig
from storyloom.desktop.config import save_desktop_config
from storyloom.localgen.catalog import (
    catalog_models,
    find_model_by_filename,
    get_model,
    load_catalog,
    model_files,
    public_model,
    recommend_models,
)
from storyloom.localgen.comfy import (
    COMFYUI_DEFAULT_URL,
    find_comfyui_installs,
    probe_comfyui,
    running_comfyui_paths,
)
from storyloom.localgen.comfy import start_comfyui as launch_comfyui
from storyloom.localgen.downloads import (
    get_download_manager,
    registered_download_managers,
)
from storyloom.localgen.hardware import probe_hardware
from storyloom.providers.image.registry import create_image

DEFAULT_TEST_PROMPT = (
    "A quiet writing desk beside a window at dusk, a warm lamp, an open notebook, "
    "soft painterly illustration, highly detailed"
)
DEFAULT_TEST_NEGATIVE = "text, watermark, low quality, blurry"

StepCallback = Callable[[dict[str, Any]], None]


def _png_dimensions(content: bytes) -> tuple[int, int] | None:
    if len(content) >= 24 and content[:8] == b"\x89PNG\r\n\x1a\n":
        width = int.from_bytes(content[16:20], "big")
        height = int.from_bytes(content[20:24], "big")
        if width > 0 and height > 0:
            return width, height
    return None


class LocalImageService:
    """Expose hardware probing, model recommendation, downloads and ComfyUI setup."""

    def __init__(
        self,
        config: StoryConfig,
        *,
        catalog: Any = None,
        models_root: Path | str | None = None,
        installs: list[dict[str, Any]] | None = None,
    ) -> None:
        self.config = config
        self._catalog: Any = catalog if catalog is not None else load_catalog()
        self._models_root = Path(str(models_root)).expanduser() if models_root else None
        self._installs = list(installs) if installs is not None else None

    # -- helpers --------------------------------------------------------------

    def _models(self) -> list[dict[str, Any]]:
        return catalog_models(self._catalog)

    def _current_base_url(self) -> str:
        image = self.config.image
        if image.base_url and image.provider in {"comfyui", "none"}:
            return image.base_url.rstrip("/")
        return COMFYUI_DEFAULT_URL

    @staticmethod
    def _normalize_base_url(value: str | None) -> str:
        text = str(value or "").strip()
        if text and "://" not in text:
            text = f"http://{text}"
        return text.rstrip("/")

    def _config_summary(self) -> dict[str, str]:
        image = self.config.image
        return {
            "provider": image.provider,
            "base_url": image.base_url,
            "model": image.model,
            "workflow": image.workflow,
        }

    def _install_candidates(self) -> list[dict[str, Any]]:
        if self._installs is not None:
            return [dict(item) for item in self._installs if isinstance(item, dict)]
        return find_comfyui_installs()

    def _resolve_models_root(
        self,
        active: dict[str, Any] | None,
        override: Path | str | None = None,
    ) -> Path:
        if override is not None:
            return Path(str(override)).expanduser().resolve()
        if self._models_root is not None:
            return self._models_root.expanduser().resolve()
        if active is not None and active.get("models_dir"):
            return Path(str(active["models_dir"])).expanduser().resolve()
        return (Path(self.config.data_dir) / "models").expanduser().resolve()

    @staticmethod
    def _list_checkpoints(install: dict[str, Any]) -> list[str]:
        directory = Path(str(install.get("checkpoints_dir") or ""))
        try:
            if directory.is_dir():
                return [entry.name for entry in directory.iterdir() if entry.is_file()]
        except OSError:
            return []
        return []

    def _active_install(
        self,
        installs: list[dict[str, Any]],
        running: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not installs:
            return None
        running_paths = {path.lower() for path in running_comfyui_paths()}
        running_checkpoints = set(running.get("checkpoints") or []) if running.get("ok") else set()
        configured_model = str(self.config.image.model or "").strip()
        best: tuple[tuple[float, int, int], dict[str, Any]] | None = None
        for index, install in enumerate(installs):
            score = 0.0
            path = str(install.get("path") or "")
            if path.lower() in running_paths:
                score += 100
            names = self._list_checkpoints(install)
            if running_checkpoints:
                overlap = len(set(names) & running_checkpoints)
                if overlap:
                    score += 10 + overlap * 2
            if configured_model and configured_model in names:
                score += 20
            key = (score, 1 if install.get("portable") else 0, -index)
            if best is None or key > best[0]:
                best = (key, install)
        return best[1]

    @staticmethod
    def _apply_running_hardware(
        hardware: dict[str, Any], running: dict[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(running, dict) or not running.get("ok"):
            return hardware
        merged = dict(hardware)
        devices = [item for item in (running.get("devices") or []) if isinstance(item, dict)]
        best: dict[str, Any] | None = None
        for device in devices:
            vram = float(device.get("vram_total_gb") or 0.0)
            if vram > 0 and (best is None or vram > float(best.get("vram_total_gb") or 0.0)):
                best = device
        if best is not None:
            # ComfyUI device names can carry backend suffixes (e.g. cudaMallocAsync);
            # keep the cleaner hardware name when the probe already found one.
            merged["gpu_name"] = str(merged.get("gpu_name") or best.get("name") or "")
            merged["vram_gb"] = round(float(best.get("vram_total_gb") or 0.0), 1)
            merged["has_gpu"] = True
            merged["gpu_count"] = max(int(merged.get("gpu_count") or 0), len(devices))
            merged["gpu_source"] = "comfyui"
        ram_total = float(running.get("ram_total_gb") or 0.0)
        if ram_total > 0:
            merged["ram_gb"] = float(round(ram_total))
            merged["ram_source"] = "comfyui"
        return merged

    # -- discovery and recommendation ------------------------------------------

    def discover(self, *, models_root: Path | str | None = None) -> dict[str, Any]:
        installs = self._install_candidates()
        running = probe_comfyui(self._current_base_url())
        active = self._active_install(installs, running)
        root = self._resolve_models_root(active, models_root)
        hardware = probe_hardware(root)
        hardware = self._apply_running_hardware(hardware, running)
        return {
            "hardware": hardware,
            "installs": installs,
            "active_install": active,
            "running": running,
            "models_root": str(root),
            "configured": self._config_summary(),
        }

    def _installed_filenames(self, report: dict[str, Any], root: Path) -> set[str]:
        names: set[str] = set()
        running = report.get("running") or {}
        running_names = set(running.get("checkpoints") or []) if running.get("ok") else set()
        candidates: list[Path] = []
        for install in report.get("installs") or []:
            models_dir = install.get("models_dir") if isinstance(install, dict) else None
            if models_dir:
                candidates.append(Path(str(models_dir)))
        candidates.append(root)
        if self._models_root is not None:
            candidates.insert(0, self._models_root)
        roots: list[Path] = []
        seen: set[str] = set()
        for directory in candidates:
            try:
                resolved = directory.expanduser().resolve()
            except OSError:
                continue
            key = str(resolved).lower() if os.name == "nt" else str(resolved)
            if key in seen:
                continue
            seen.add(key)
            roots.append(resolved)
        for model in self._models():
            for entry in model_files(model):
                filename = str(entry.get("filename") or "")
                dest = str(entry.get("dest") or "checkpoints")
                if not filename:
                    continue
                if dest == "checkpoints" and filename in running_names:
                    names.add(filename)
                    continue
                size = int(entry.get("size_bytes") or 0)
                for directory in roots:
                    target = directory / dest / filename
                    try:
                        if target.is_file() and target.stat().st_size == size:
                            names.add(filename)
                            break
                    except OSError:
                        continue
        return names

    def recommendations(self, models_root: Path | str | None = None) -> dict[str, Any]:
        report = self.discover(models_root=models_root)
        root = Path(str(report["models_root"]))
        installed = self._installed_filenames(report, root)
        evaluated = recommend_models(self._catalog, report["hardware"], installed_ids=installed)
        report["models"] = evaluated["models"]
        report["primary"] = evaluated["primary"]
        report["recommended_id"] = evaluated["recommended_id"]
        return report

    # -- downloads ------------------------------------------------------------

    def _default_download_root(self) -> Path:
        return Path(str(self.discover()["models_root"]))

    def start_download(
        self, model_id: str, *, target_root: Path | str | None = None
    ) -> dict[str, Any]:
        model = get_model(self._catalog, model_id)
        root = (
            Path(str(target_root)).expanduser().resolve()
            if target_root is not None
            else self._default_download_root()
        )
        manager = get_download_manager(root)
        return manager.start(model, target_root=root)

    def download_status(self, model_id: str) -> dict[str, Any] | None:
        get_model(self._catalog, model_id)
        for manager in registered_download_managers():
            task = manager.status(model_id)
            if task is not None:
                return task
        return None

    def downloads(self) -> list[dict[str, Any]]:
        tasks: list[dict[str, Any]] = []
        for manager in registered_download_managers():
            tasks.extend(manager.list())
        tasks.sort(key=lambda task: float(task.get("started_at") or 0.0))
        return tasks

    def cancel_download(self, model_id: str) -> dict[str, Any] | None:
        get_model(self._catalog, model_id)
        for manager in registered_download_managers():
            if manager.status(model_id) is not None:
                return manager.cancel(model_id)
        return None

    # -- ComfyUI setup and checks --------------------------------------------

    @staticmethod
    def _pick_install(
        installs: list[dict[str, Any]],
        install_path: str | Path | None,
        active: dict[str, Any] | None,
    ) -> dict[str, Any] | None:
        if install_path is not None:
            try:
                target = Path(str(install_path)).expanduser().resolve()
            except OSError:
                return None
            for item in installs:
                for key in ("path", "root"):
                    value = item.get(key)
                    if not value:
                        continue
                    try:
                        if Path(str(value)).expanduser().resolve() == target:
                            return item
                    except OSError:
                        continue
            return None
        if isinstance(active, dict):
            return active
        return installs[0] if installs else None

    def start_comfyui(
        self,
        *,
        base_url: str | None = None,
        install_path: str | Path | None = None,
        timeout: float = 90.0,
        progress: StepCallback | None = None,
    ) -> dict[str, Any]:
        report = self.discover()
        current = self._current_base_url()
        base = self._normalize_base_url(base_url) or current
        server = report["running"] if base == current else probe_comfyui(base)
        install = self._pick_install(
            report.get("installs") or [], install_path, report.get("active_install")
        )
        if install_path is not None and install is None:
            return {
                "ok": False,
                "started": False,
                "already_running": False,
                "detail": "The selected path is not a detected ComfyUI installation.",
                "install": None,
                "base_url": base,
            }
        if server.get("ok"):
            return {
                "ok": True,
                "started": False,
                "already_running": True,
                "detail": f"ComfyUI is already running at {base}.",
                "install": install,
                "base_url": base,
            }
        result = launch_comfyui(install, base_url=base, timeout=timeout, progress=progress)
        result.setdefault("base_url", base)
        return result

    def _setup_failure(
        self,
        message: str,
        model: dict[str, Any] | None,
        install: dict[str, Any] | None,
        base: str,
        server: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "ok": False,
            "message": message,
            "model": model,
            "install": install,
            "base_url": base,
            "started": False,
            "server": server,
            "persisted": False,
            "config": self._config_summary(),
        }

    def setup(
        self,
        model_id: str | None = None,
        *,
        base_url: str | None = None,
        install_path: str | Path | None = None,
        start_comfyui: bool = True,
        persist: bool = True,
        timeout: float = 60.0,
    ) -> dict[str, Any]:
        report = self.recommendations()
        if model_id:
            model = get_model(self._catalog, model_id)
            entry = next(
                (item for item in report["models"] if item.get("id") == model_id),
                public_model(model),
            )
        else:
            primary = report.get("primary")
            if not isinstance(primary, dict) or not primary.get("id"):
                raise ValueError(
                    "No local image model is runnable on this computer. Free some disk space "
                    "or install a model manually first."
                )
            model_id = str(primary["id"])
            entry = primary
            model = get_model(self._catalog, model_id)
        base = self._normalize_base_url(base_url)
        if not base and self.config.image.provider == "comfyui":
            base = self._normalize_base_url(self.config.image.base_url)
        if not base and report.get("running", {}).get("ok"):
            base = self._normalize_base_url(report["running"].get("base_url"))
        if not base:
            base = COMFYUI_DEFAULT_URL
        install = self._pick_install(
            report.get("installs") or [], install_path, report.get("active_install")
        )
        current = self._normalize_base_url(self._current_base_url())
        server = report["running"] if base == current else probe_comfyui(base)
        if install_path is not None and install is None:
            return self._setup_failure(
                "The selected path is not a detected ComfyUI installation.",
                entry,
                None,
                base,
                server,
            )
        started = False
        if not server.get("ok"):
            if not start_comfyui:
                return self._setup_failure(
                    f"ComfyUI is not reachable at {base}: {server.get('error') or 'no response'}.",
                    entry,
                    install,
                    base,
                    server,
                )
            if install is None:
                return self._setup_failure(
                    "ComfyUI was not found on this computer. Install ComfyUI first, or start "
                    f"it manually at {base}.",
                    entry,
                    install,
                    base,
                    server,
                )
            launched = launch_comfyui(install, base_url=base, timeout=timeout)
            if not launched.get("ok"):
                return self._setup_failure(
                    str(launched.get("detail") or "ComfyUI could not be started."),
                    entry,
                    install,
                    base,
                    probe_comfyui(base),
                )
            started = bool(launched.get("started"))
            server = probe_comfyui(base)
            if not server.get("ok"):
                server = {
                    "ok": True,
                    "base_url": base,
                    "version": "",
                    "devices": [],
                    "ram_total_gb": 0.0,
                    "checkpoints": [],
                    "error": "",
                }
        updates = {
            "provider": "comfyui",
            "base_url": base,
            "model": str(model["filename"]),
            "workflow": str(model["workflow"]),
            "auto_detect": True,
        }
        self.config.image = self.config.image.model_copy(update=updates)
        persisted = False
        if persist and not self.config.app.demo_mode:
            try:
                save_desktop_config(self.config, self.config.source_path)
            except Exception as exc:
                return self._setup_failure(
                    f"ComfyUI was configured in memory, but the settings file could not be "
                    f"saved: {exc}",
                    entry,
                    install,
                    base,
                    server,
                )
            persisted = True
        return {
            "ok": True,
            "message": (f"ComfyUI is configured at {base} with {model.get('name') or model_id}."),
            "model": entry,
            "install": install,
            "base_url": base,
            "started": started,
            "server": server,
            "persisted": persisted,
            "config": self._config_summary(),
        }

    def _check_workflow(self, image: Any) -> tuple[bool, str]:
        if image.provider != "comfyui":
            return False, f"Image provider is '{image.provider}', not 'comfyui'."
        try:
            provider = create_image(image, self.config)
            health = self._run_async(provider.health())
        except Exception as exc:
            return False, (str(exc) or "Workflow check failed.")[:240]
        if not isinstance(health, dict):
            return False, "Workflow health check returned no result."
        detail = str(health.get("detail") or "")
        if not health.get("ok"):
            return False, detail or "The ComfyUI server or workflow check failed."
        bindings = health.get("bindings")
        if isinstance(bindings, dict) and "positive" not in bindings:
            return False, detail or "No prompt node was detected in the workflow."
        try:
            name = Path(str(image.workflow)).name
        except (TypeError, ValueError):
            name = str(image.workflow)
        return True, f"Workflow loaded: {name}"

    @staticmethod
    def _check_model_step(server: dict[str, Any], wanted: str) -> tuple[bool, str]:
        if not wanted:
            return False, "No checkpoint is configured."
        if not server.get("ok"):
            return False, "ComfyUI is not reachable; cannot verify the checkpoint."
        checkpoints = server.get("checkpoints") or []
        if not isinstance(checkpoints, list) or not checkpoints:
            return False, "The ComfyUI server did not report any checkpoints."
        if wanted in checkpoints:
            return True, f"Checkpoint is available: {wanted}"
        return False, f"Checkpoint not found on the server: {wanted}"

    def check(self, *, test: bool = False, model_id: str | None = None) -> dict[str, Any]:
        image = self.config.image
        base = (image.base_url or "").strip().rstrip("/")
        wanted = str(image.model or "").strip()
        if model_id:
            wanted = str(get_model(self._catalog, model_id)["filename"])
        problems: list[str] = []
        if image.provider != "comfyui":
            problems.append(f"image provider is '{image.provider}'")
        if not base:
            problems.append("no base_url")
        if not wanted:
            problems.append("no model")
        config_ok = not problems
        steps: list[dict[str, Any]] = [
            {
                "id": "config",
                "label": "Image backend configuration",
                "ok": config_ok,
                "detail": (
                    f"{wanted} @ {base}"
                    if config_ok
                    else "Missing or wrong: " + ", ".join(problems)
                ),
            }
        ]
        server = probe_comfyui(base or COMFYUI_DEFAULT_URL)
        if server.get("ok"):
            version = str(server.get("version") or "").strip()
            server_detail = (
                f"ComfyUI {version} at {server.get('base_url') or base}".strip()
                if version
                else f"ComfyUI at {server.get('base_url') or base}".strip()
            )
        else:
            server_detail = str(server.get("error") or "ComfyUI is not reachable.")
        steps.append(
            {
                "id": "server",
                "label": "ComfyUI service",
                "ok": bool(server.get("ok")),
                "detail": server_detail,
            }
        )
        workflow_ok, workflow_detail = self._check_workflow(image)
        steps.append(
            {
                "id": "workflow",
                "label": "Workflow and bindings",
                "ok": workflow_ok,
                "detail": workflow_detail,
            }
        )
        model_ok, model_detail = self._check_model_step(server, wanted)
        steps.append(
            {
                "id": "model",
                "label": "Checkpoint",
                "ok": model_ok,
                "detail": model_detail,
            }
        )
        test_result: dict[str, Any] | None = None
        if test:
            test_result = self.test_generation()
            steps.append(
                {
                    "id": "test",
                    "label": "Test image",
                    "ok": bool(test_result.get("ok")),
                    "detail": str(test_result.get("image_path") or test_result.get("error") or ""),
                }
            )
        required_ok = all(step["ok"] for step in steps if step["id"] != "test")
        ok = required_ok and (not test or bool(test_result and test_result.get("ok")))
        return {
            "ok": ok,
            "steps": steps,
            "server": server,
            "installed": bool(model_ok),
            "test": test_result,
        }

    def test_generation(self, prompt: str | None = None, *, seed: int = 20260101) -> dict[str, Any]:
        image = self.config.image
        text = str(prompt or DEFAULT_TEST_PROMPT)
        result: dict[str, Any] = {
            "ok": False,
            "image_path": "",
            "seed": int(seed),
            "width": 0,
            "height": 0,
            "elapsed_seconds": 0.0,
            "prompt": text,
            "error": "",
        }
        width, height = 1024, 1024
        model = find_model_by_filename(self._catalog, image.model)
        if model is not None:
            width = int(model.get("sample_width") or 1024)
            height = int(model.get("sample_height") or 1024)
        result["width"] = width
        result["height"] = height
        if image.provider != "comfyui":
            result["error"] = (
                "The image backend is not configured for ComfyUI. Run setup first, "
                "or select ComfyUI in Settings."
            )
            return result
        request = {
            "positive": text,
            "negative": DEFAULT_TEST_NEGATIVE,
            "seed": int(seed),
            "width": width,
            "height": height,
        }
        started = time.perf_counter()
        try:
            provider = create_image(image, self.config)
            generated = self._run_async(provider.generate(request))
            if not generated:
                raise ValueError("The image provider returned no images.")
            first = generated[0]
            try:
                content = base64.b64decode(str(first.get("content") or ""), validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("The image provider returned invalid image data.") from exc
            if not content:
                raise ValueError("The generated image was empty.")
            dimensions = _png_dimensions(content)
            if dimensions is not None:
                width, height = dimensions
                result["width"] = width
                result["height"] = height
            folder = Path(self.config.data_dir) / "images"
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            path = folder / f"localgen-test-{stamp}.png"
            path.write_bytes(content)
            try:
                used_seed = int(first.get("seed", seed))
            except (TypeError, ValueError):
                used_seed = int(seed)
            result.update(
                ok=True,
                image_path=str(path),
                seed=used_seed,
                elapsed_seconds=round(time.perf_counter() - started, 2),
            )
            return result
        except Exception as exc:
            result["elapsed_seconds"] = round(time.perf_counter() - started, 2)
            result["error"] = (str(exc) or exc.__class__.__name__)[:500]
            return result

    @staticmethod
    def _run_async(coro: Coroutine[Any, Any, Any]) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()
