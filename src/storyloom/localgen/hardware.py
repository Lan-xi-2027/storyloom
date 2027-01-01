"""Hardware probing for the local image deployment assistant.

Every probe degrades gracefully: a missing driver, a failing subprocess or an
unreadable registry key must never break the page. External calls are kept in
small helpers so tests can monkeypatch them.
"""

from __future__ import annotations

import ctypes
import math
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

IS_WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
GIB = 1024**3
GB = 1_000_000_000

_WMI_IGNORED = (
    "microsoft basic display adapter",
    "microsoft remote display adapter",
    "microsoft hyper-v video",
    "microsoft basic render driver",
    "virtual display",
)


def _hidden_subprocess_kwargs() -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "check": False,
    }
    if IS_WINDOWS:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    return kwargs


def _run_hidden(args: list[str], timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(args, timeout=timeout, **_hidden_subprocess_kwargs())


def _attempt(func, default):  # type: ignore[no-untyped-def]
    try:
        return func()
    except Exception:
        return default


def _find_nvidia_smi() -> str | None:
    found = shutil.which("nvidia-smi")
    if found:
        return found
    candidates: list[Path] = []
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    candidates.append(Path(system_root) / "System32" / "nvidia-smi.exe")
    candidates.append(Path(r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def _parse_nvidia_smi_output(output: str) -> list[dict[str, Any]]:
    gpus: list[dict[str, Any]] = []
    for line in (output or "").splitlines():
        text = line.strip()
        if not text or "," not in text:
            continue
        name, memory = text.rsplit(",", 1)
        name = name.strip()
        match = re.search(r"(\d+(?:\.\d+)?)", memory)
        if not name or not match:
            continue
        try:
            mib = float(match.group(1))
        except ValueError:
            continue
        gpus.append({"name": name, "vram_gb": round(mib / 1024, 2)})
    return gpus


def _nvidia_gpus() -> list[dict[str, Any]]:
    executable = _find_nvidia_smi()
    if not executable:
        return []
    result = _run_hidden(
        [
            executable,
            "--query-gpu=name,memory.total",
            "--format=csv,noheader,nounits",
        ],
        timeout=5.0,
    )
    if result.returncode != 0:
        return []
    return _parse_nvidia_smi_output(result.stdout)


def _powershell_executable() -> str | None:
    found = shutil.which("powershell")
    if found:
        return found
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    candidate = Path(system_root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return str(candidate) if candidate.is_file() else None


def _windows_gpu_names() -> list[str]:
    if not IS_WINDOWS:
        return []
    executable = _powershell_executable()
    if not executable:
        return []
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"
    )
    result = _run_hidden([executable, "-NoProfile", "-NonInteractive", "-Command", script], 5.0)
    if result.returncode != 0:
        return []
    names: list[str] = []
    for line in (result.stdout or "").splitlines():
        name = line.strip()
        if not name:
            continue
        lowered = name.lower()
        if any(ignored in lowered for ignored in _WMI_IGNORED):
            continue
        if name not in names:
            names.append(name)
    return names


def _windows_total_ram_bytes() -> int | None:
    if not IS_WINDOWS:
        return None

    class MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatusEx()
    status.dwLength = ctypes.sizeof(MemoryStatusEx)
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        if not kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
    except Exception:
        return None
    return int(status.ullTotalPhys)


def _read_proc_meminfo_bytes() -> int | None:
    path = Path("/proc/meminfo")
    if not path.is_file():
        return None
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("MemTotal:"):
                parts = line.split()
                if len(parts) >= 2:
                    return int(parts[1]) * 1024
    except (OSError, ValueError):
        return None
    return None


def _sysctl_ram_bytes() -> int | None:
    if platform.system() != "Darwin":
        return None
    executable = shutil.which("sysctl")
    if not executable:
        return None
    result = _run_hidden([executable, "-n", "hw.memsize"], timeout=3.0)
    if result.returncode != 0:
        return None
    try:
        return int(result.stdout.strip())
    except ValueError:
        return None


def _total_ram_bytes() -> int:
    """Return total physical memory in bytes, or 0 when it cannot be read."""
    if IS_WINDOWS:
        value = _attempt(_windows_total_ram_bytes, None)
        if value:
            return int(value)
    value = _attempt(_read_proc_meminfo_bytes, None)
    if value:
        return int(value)
    value = _attempt(_sysctl_ram_bytes, None)
    if value:
        return int(value)
    return 0


def _total_ram_gb() -> float:
    total = _total_ram_bytes()
    if total <= 0:
        return 0.0
    # Installed RAM is a nominal capacity; report it in whole GiB so a 32 GB
    # machine satisfies a 32 GB requirement even though firmware reserves some.
    return float(round(total / GIB))


def _windows_cpu_name() -> str:
    if not IS_WINDOWS:
        return ""
    try:
        import winreg
    except ImportError:
        return ""
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
        ) as key:
            value, _kind = winreg.QueryValueEx(key, "ProcessorNameString")
            return str(value).strip()
    except OSError:
        return ""


def _linux_cpu_name() -> str:
    path = Path("/proc/cpuinfo")
    if not path.is_file():
        return ""
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.lower().startswith("model name"):
                _, _, value = line.partition(":")
                return value.strip()
    except OSError:
        return ""
    return ""


def _cpu_name() -> str:
    name = _attempt(_windows_cpu_name, "")
    if not name:
        name = _attempt(_linux_cpu_name, "")
    if not name:
        name = platform.processor() or ""
    return str(name).strip()


def _cpu_threads() -> int:
    return int(os.cpu_count() or 0)


def _prepare_models_dir(target_dir: Path | str | None) -> tuple[str, Path]:
    """Return (models dir to report, existing anchor directory for disk checks)."""
    if target_dir is None:
        cwd = Path.cwd()
        anchor = cwd if cwd.exists() else Path(Path.cwd().anchor or str(cwd))
        return str(anchor), anchor
    raw = Path(str(target_dir)).expanduser()
    try:
        resolved = raw.resolve()
    except OSError:
        resolved = raw.absolute()
    anchor = resolved
    while not anchor.exists():
        parent = anchor.parent
        if parent == anchor:
            break
        anchor = parent
    if not anchor.exists():
        fallback = Path(Path.cwd().anchor or str(Path.cwd()))
        if not fallback.exists():
            fallback = Path.cwd()
        return str(fallback), fallback
    return str(resolved), anchor


def _disk_usage_gb(path: Path | str) -> tuple[float, float]:
    usage = shutil.disk_usage(str(path))
    return round(usage.free / GB, 1), round(usage.total / GB, 1)


def probe_hardware(target_dir: Path | str | None = None) -> dict[str, Any]:
    """Probe CPU, RAM, GPU/VRAM and disk space without raising on failures."""
    models_dir, anchor = _prepare_models_dir(target_dir)

    gpus: list[dict[str, Any]] = []
    source = "none"
    nvidia = _attempt(_nvidia_gpus, [])
    if nvidia:
        gpus = [
            {"name": str(item.get("name") or ""), "vram_gb": float(item.get("vram_gb") or 0.0)}
            for item in nvidia
            if item.get("name")
        ]
        if gpus:
            source = "nvidia-smi"
    if not gpus and IS_WINDOWS:
        names = _attempt(_windows_gpu_names, [])
        if names:
            gpus = [{"name": name, "vram_gb": 0.0} for name in names]
            source = "wmi"

    gpu_count = len(gpus)
    if gpus:
        best = max(gpus, key=lambda item: float(item.get("vram_gb") or 0.0))
        gpu_name = str(best.get("name") or "")
        vram_gb = round(float(best.get("vram_gb") or 0.0), 1)
    else:
        gpu_name = ""
        vram_gb = 0.0

    disk_free_gb, disk_total_gb = _attempt(lambda: _disk_usage_gb(anchor), (0.0, 0.0))
    try:
        os_label = platform.platform()
    except Exception:
        os_label = platform.system()

    return {
        "platform": os_label,
        "platform_system": platform.system(),
        "cpu": _attempt(_cpu_name, ""),
        "cpu_threads": _attempt(_cpu_threads, 0),
        "ram_gb": _attempt(_total_ram_gb, 0.0),
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "gpu_count": gpu_count,
        "has_gpu": gpu_count > 0,
        "gpu_source": source,
        "gpus": gpus,
        "disk_free_gb": disk_free_gb,
        "disk_total_gb": disk_total_gb,
        "models_dir": models_dir,
    }


def format_gb(value: float) -> str:
    """Format a GB value without a trailing ``.0``."""
    if value is None or math.isnan(float(value)):
        return "0"
    return f"{float(value):g}"
