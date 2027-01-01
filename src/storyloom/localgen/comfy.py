"""Discover, probe, and launch a local ComfyUI installation."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

COMFYUI_DEFAULT_URL = "http://127.0.0.1:8188"
GIB = 1024**3
IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
RUNNING_CACHE_SECONDS = 12.0

_PROCESS_LOCK = threading.Lock()
_PROCESS_CACHE: dict[str, Any] = {"at": 0.0, "paths": []}


# -- process helpers ----------------------------------------------------------


def _run_hidden(args: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str] | None:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "check": False,
    }
    if IS_WINDOWS:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        return subprocess.run(args, **kwargs)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _powershell_executable() -> str | None:
    found = shutil.which("powershell")
    if found:
        return found
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate) if candidate.is_file() else None


def _command_line_tokens(command: str) -> list[str]:
    tokens: list[str] = []
    for quoted, bare in re.findall(r'"([^"]+)"|(\S+)', command or ""):
        token = quoted or bare
        if token:
            tokens.append(token)
    return tokens


def _install_from_running_process(executable: str, command: str) -> list[str]:
    found: list[str] = []

    def add(candidate: Path) -> None:
        try:
            if (candidate / "main.py").is_file():
                resolved = str(candidate.resolve())
                if resolved not in found:
                    found.append(resolved)
        except OSError:
            return

    for token in _command_line_tokens(command):
        if token.lower().endswith("main.py"):
            try:
                candidate = Path(token)
                if not candidate.is_absolute() and executable:
                    candidate = Path(executable).parent / candidate
                add(candidate.parent)
            except OSError:
                continue
    if not executable:
        return found
    try:
        exe = Path(executable)
    except OSError:
        return found
    parents = [exe.parent, *exe.parents]
    for parent in parents[:8]:
        add(parent)
        if parent.name.lower() in {"python_embeded", "python_embedded"}:
            add(parent / "ComfyUI")
    return found


def _windows_running_comfyui_paths() -> list[str]:
    if not IS_WINDOWS:
        return []
    executable = _powershell_executable()
    if not executable:
        return []
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$p = Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -match 'ComfyUI' -and $_.CommandLine -match 'main\\.py' } | "
        "Select-Object ExecutablePath,CommandLine; $p | ConvertTo-Json -Compress"
    )
    result = _run_hidden([executable, "-NoProfile", "-NonInteractive", "-Command", script], 5.0)
    if result is None or result.returncode != 0:
        return []
    text = (result.stdout or "").strip()
    if not text:
        return []
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []
    paths: list[str] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        command = str(item.get("CommandLine") or "")
        exe = str(item.get("ExecutablePath") or "")
        if "comfyui" not in command.lower() or "main.py" not in command.lower():
            continue
        for path in _install_from_running_process(exe, command):
            if path not in paths:
                paths.append(path)
    return paths


def running_comfyui_paths(*, use_cache: bool = True) -> list[str]:
    """Best-effort list of ComfyUI folders owned by running python processes."""
    now = time.monotonic()
    with _PROCESS_LOCK:
        if use_cache and now - float(_PROCESS_CACHE["at"]) < RUNNING_CACHE_SECONDS:
            return list(_PROCESS_CACHE["paths"])
    paths = _windows_running_comfyui_paths() if IS_WINDOWS else []
    with _PROCESS_LOCK:
        _PROCESS_CACHE["at"] = now
        _PROCESS_CACHE["paths"] = paths
    return list(paths)


# -- installation discovery ---------------------------------------------------


def _candidate_dirs(extra_paths: Iterable[str | Path] | None = None) -> list[Path]:
    candidates: list[Path] = []

    def add(value: Any) -> None:
        if not value:
            return
        try:
            candidates.append(Path(str(value)).expanduser())
        except (TypeError, ValueError):
            return

    for name in ("COMFYUI_DIR", "COMFYUI_PATH"):
        add(os.environ.get(name))
    for item in extra_paths or ():
        add(item)
    try:
        home = Path.home()
    except (RuntimeError, KeyError):
        home = Path(os.environ.get("USERPROFILE", os.environ.get("HOME", ".")))
    add(home / "ComfyUI")
    add(home / "ComfyUI_windows_portable")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        add(Path(local) / "Programs" / "ComfyUI")
        add(Path(local) / "ComfyUI")
    if IS_WINDOWS:
        for letter in "CDEFGHI":
            drive = Path(f"{letter}:\\")
            try:
                if not drive.exists():
                    continue
            except OSError:
                continue
            add(drive / "ComfyUI")
            add(drive / "ComfyUI" / "ComfyUI_windows_portable")
            add(drive / "ComfyUI" / "ComfyUI")
            add(drive / "ComfyUI_windows_portable")
            add(drive / "ComfyUI_windows_portable" / "ComfyUI")
            installs = drive / "Comfy-Desktop" / "ComfyUI-Installs"
            add(installs)
            try:
                if installs.is_dir():
                    for child in sorted(installs.iterdir(), key=lambda item: item.name.lower()):
                        add(child)
            except OSError:
                continue
    return candidates


def _resolve_install(candidate: Path) -> Path | None:
    try:
        if not candidate.exists():
            return None
        if (candidate / "main.py").is_file():
            return candidate.resolve()
        nested = candidate / "ComfyUI"
        if (nested / "main.py").is_file():
            return nested.resolve()
    except OSError:
        return None
    return None


def _within(candidate: Path, roots: Iterable[Path]) -> bool:
    try:
        resolved = candidate.resolve()
    except OSError:
        return False
    for root in roots:
        try:
            if resolved == root.resolve() or resolved.is_relative_to(root.resolve()):
                return True
        except OSError:
            continue
    return False


def _find_python(path: Path, root: Path) -> str | None:
    candidates = [
        root / "python_embeded" / "python.exe",
        root / "python_embeded" / "bin" / "python",
        path / ".venv" / "Scripts" / "python.exe",
        root / ".venv" / "Scripts" / "python.exe",
        path / ".venv" / "bin" / "python",
        root / ".venv" / "bin" / "python",
        path / "venv" / "Scripts" / "python.exe",
        root / "venv" / "Scripts" / "python.exe",
        root / "standalone-env" / "Scripts" / "python.exe",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def _find_launcher(path: Path, root: Path) -> str | None:
    candidates = [
        root / "run_nvidia_gpu.bat",
        root / "run_cpu.bat",
        path / "run_nvidia_gpu.bat",
        path / "run_cpu.bat",
    ]
    for candidate in candidates:
        try:
            if candidate.is_file():
                return str(candidate)
        except OSError:
            continue
    return None


def _describe_install(path: Path) -> dict[str, Any]:
    root = path.parent
    models_dir = path / "models"
    checkpoints_dir = models_dir / "checkpoints"
    portable = any(
        (root / name).exists() for name in ("python_embeded", "run_nvidia_gpu.bat", "run_cpu.bat")
    )
    return {
        "path": str(path),
        "models_dir": str(models_dir),
        "checkpoints_dir": str(checkpoints_dir),
        "root": str(root),
        "launcher": _find_launcher(path, root),
        "python": _find_python(path, root),
        "portable": portable,
    }


def find_comfyui_installs(extra_paths: Iterable[str | Path] | None = None) -> list[dict[str, Any]]:
    """Return discovered ComfyUI installs (portable builds first), deduplicated."""
    installs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for candidate in _candidate_dirs(extra_paths):
        path = _resolve_install(candidate)
        if path is None:
            continue
        key = str(path).lower() if IS_WINDOWS else str(path)
        if key in seen:
            continue
        seen.add(key)
        installs.append(_describe_install(path))
    installs.sort(
        key=lambda item: (
            0 if item.get("portable") else 1,
            str(item.get("path") or "").lower(),
        )
    )
    return installs


# -- probing ------------------------------------------------------------------


def _checkpoint_list(client: httpx.Client) -> list[str]:
    names: list[str] = []
    try:
        response = client.get("/models/checkpoints")
        if response.status_code == 200:
            data = response.json()
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, str) and item.strip():
                        names.append(item.strip())
                    elif isinstance(item, dict) and item.get("name"):
                        names.append(str(item["name"]))
            elif isinstance(data, dict):
                for item in data.get("checkpoints") or []:
                    if isinstance(item, str) and item.strip():
                        names.append(item.strip())
    except (httpx.HTTPError, ValueError, TypeError):
        names = []
    if names:
        return names
    try:
        response = client.get("/object_info/CheckpointLoaderSimple")
        if response.status_code != 200:
            return []
        payload = response.json()
        info = payload.get("CheckpointLoaderSimple") if isinstance(payload, dict) else None
        inputs = info.get("input") if isinstance(info, dict) else None
        required = inputs.get("required") if isinstance(inputs, dict) else None
        spec = required.get("ckpt_name") if isinstance(required, dict) else None
        options = spec[0] if isinstance(spec, list) and spec else []
        if isinstance(options, list):
            names = [str(item) for item in options if isinstance(item, str)]
    except (httpx.HTTPError, ValueError, TypeError, KeyError, IndexError):
        return []
    return names


def probe_comfyui(
    base_url: str = COMFYUI_DEFAULT_URL,
    timeout: float = 1.0,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Probe a ComfyUI server; never raises, reports a readable error instead."""
    base = str(base_url or COMFYUI_DEFAULT_URL).strip().rstrip("/")
    result: dict[str, Any] = {
        "ok": False,
        "base_url": base,
        "version": "",
        "devices": [],
        "ram_total_gb": 0.0,
        "checkpoints": [],
        "error": "",
    }
    try:
        kwargs: dict[str, Any] = {"base_url": base, "timeout": timeout}
        if transport is not None:
            kwargs["transport"] = transport
        with httpx.Client(**kwargs) as client:
            try:
                response = client.get("/system_stats")
            except httpx.TimeoutException:
                result["error"] = f"ComfyUI at {base} did not respond within {timeout:g}s."
                return result
            except httpx.HTTPError:
                result["error"] = f"Cannot connect to ComfyUI at {base}."
                return result
            if response.status_code != 200:
                result["error"] = f"ComfyUI at {base} returned HTTP {response.status_code}."
                return result
            try:
                payload = response.json()
            except ValueError:
                result["error"] = f"ComfyUI at {base} returned an unexpected response."
                return result
            if not isinstance(payload, dict):
                result["error"] = f"ComfyUI at {base} returned an unexpected response."
                return result
            system = payload.get("system") if isinstance(payload.get("system"), dict) else {}
            version = str(system.get("comfyui_version") or "").strip()
            ram_total = system.get("ram_total")
            try:
                ram_gb = round(float(ram_total) / GIB) if ram_total else 0.0
            except (TypeError, ValueError):
                ram_gb = 0.0
            devices: list[dict[str, Any]] = []
            for raw in payload.get("devices") or []:
                if not isinstance(raw, dict):
                    continue
                try:
                    total = round(float(raw.get("vram_total") or 0.0) / GIB, 2)
                    free = round(float(raw.get("vram_free") or 0.0) / GIB, 2)
                except (TypeError, ValueError):
                    total = free = 0.0
                devices.append(
                    {
                        "name": str(raw.get("name") or "").strip(),
                        "vram_total_gb": total,
                        "vram_free_gb": free,
                    }
                )
            checkpoints = _checkpoint_list(client)
            result.update(
                ok=True,
                version=version,
                devices=devices,
                ram_total_gb=ram_gb,
                checkpoints=checkpoints,
            )
            return result
    except Exception as exc:  # pragma: no cover - defensive guard for exotic client errors
        result["error"] = f"Cannot probe ComfyUI at {base}: {str(exc)[:160]}"
        return result


# -- launching ----------------------------------------------------------------


def _launch_command(install: dict[str, Any], port: int) -> tuple[list[str], Path, bool] | None:
    """Build a launch command from a discovered install, never arbitrary paths."""
    try:
        path = Path(str(install.get("path") or "")).expanduser()
        root = Path(str(install.get("root") or path.parent)).expanduser()
    except (TypeError, ValueError):
        return None
    if not (path / "main.py").is_file():
        return None
    roots = (path, root)
    python = install.get("python")
    if python:
        try:
            executable = Path(str(python))
        except (TypeError, ValueError):
            executable = None
        if executable is not None and _within(executable, roots) and executable.is_file():
            portable = bool(install.get("portable"))
            args = [str(executable)]
            if portable:
                args.append("-s")
            args.append("main.py")
            if portable and IS_WINDOWS:
                args.append("--windows-standalone-build")
            args += ["--listen", "127.0.0.1", "--port", str(port)]
            return args, path, False
    launcher = install.get("launcher")
    if launcher:
        try:
            script = Path(str(launcher))
        except (TypeError, ValueError):
            script = None
        if script is not None and _within(script, roots) and script.is_file():
            if IS_WINDOWS and script.suffix.lower() in {".bat", ".cmd"}:
                command = [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(script)]
            else:
                command = [str(script)]
            return command, root, True
    return None


def start_comfyui(
    install: dict[str, Any] | None,
    *,
    base_url: str = COMFYUI_DEFAULT_URL,
    timeout: float = 90.0,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """Start a discovered ComfyUI install and wait for its HTTP API to answer."""
    base = str(base_url or COMFYUI_DEFAULT_URL).strip().rstrip("/")
    result: dict[str, Any] = {
        "ok": False,
        "started": False,
        "already_running": False,
        "detail": "",
        "install": install,
    }
    existing = probe_comfyui(base, timeout=1.0)
    if existing.get("ok"):
        result.update(
            ok=True,
            already_running=True,
            detail=f"ComfyUI is already running at {base}.",
        )
        return result
    if not isinstance(install, dict):
        result["detail"] = "No local ComfyUI installation was found."
        return result
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if host not in {"127.0.0.1", "localhost", "::1"}:
        result["detail"] = f"Only a local ComfyUI can be started; refusing {base}."
        return result
    port = parsed.port or (443 if parsed.scheme == "https" else 8188)
    prepared = _launch_command(install, port)
    if prepared is None:
        result["detail"] = "The ComfyUI installation has no runnable python or launcher."
        return result
    command, cwd, uses_launcher = prepared
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if IS_WINDOWS:
        kwargs["creationflags"] = CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    try:
        process = subprocess.Popen(command, **kwargs)
    except OSError as exc:
        result["detail"] = f"Cannot start ComfyUI: {exc}"
        return result

    started_at = time.monotonic()
    deadline = started_at + max(1.0, float(timeout))
    last_error = str(existing.get("error") or "")
    while time.monotonic() < deadline:
        time.sleep(0.6)
        elapsed = time.monotonic() - started_at
        probe = probe_comfyui(base, timeout=0.8)
        if progress is not None:
            with contextlib.suppress(Exception):
                progress({"elapsed": round(elapsed, 1), "ok": bool(probe.get("ok"))})
        if probe.get("ok"):
            result.update(
                ok=True,
                started=True,
                detail=f"ComfyUI started at {base}.",
            )
            return result
        last_error = str(probe.get("error") or last_error)
        if not uses_launcher:
            exit_code = process.poll()
            if exit_code is not None and elapsed > 2.5:
                result["detail"] = f"ComfyUI exited early (code {exit_code}): {last_error}"
                return result
    result["detail"] = (
        f"ComfyUI did not become ready within {int(timeout)}s: {last_error}"
        if last_error
        else f"ComfyUI did not become ready within {int(timeout)}s."
    )
    return result
