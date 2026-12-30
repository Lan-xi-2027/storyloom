"""Non-destructive local environment diagnostics."""

from __future__ import annotations

import asyncio
import socket
import sys
import tempfile
from dataclasses import dataclass

from storyloom.config import ConfigurationError, StoryConfig, is_loopback_host, load_config
from storyloom.providers.image.registry import create_image
from storyloom.providers.llm.registry import create_llm


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def _check_python() -> Check:
    version = sys.version_info
    return Check(
        "Python >= 3.10",
        version >= (3, 10),
        f"{version.major}.{version.minor}.{version.micro}",
    )


def _check_port(config: StoryConfig) -> Check:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind((config.app.host, config.app.port))
        detail = f"{config.app.host}:{config.app.port} is available"
        if not is_loopback_host(config.app.host):
            detail += " (WARNING: non-loopback binding)"
        return Check("Port", True, detail)
    except OSError as exc:
        return Check(
            "Port", False, f"Cannot bind {config.app.host}:{config.app.port}: {exc.strerror}"
        )


def _check_data(config: StoryConfig) -> Check:
    try:
        config.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=config.data_dir, delete=True) as handle:
            handle.write(b"ok")
        return Check("Data directory", True, "Writable")
    except OSError as exc:
        return Check("Data directory", False, f"Not writable: {exc.strerror or type(exc).__name__}")


async def run_checks(config: StoryConfig | None = None) -> list[Check]:
    selected = config or load_config(demo=False)
    checks = [_check_python(), _check_port(selected), _check_data(selected)]
    llm = await create_llm(selected.llm).health()
    checks.append(
        Check("LLM connection", llm["ok"], str(llm.get("kind") or llm.get("detail") or "OK"))
    )
    image = await create_image(selected.image, selected).health()
    checks.append(
        Check(
            "Image connection", image["ok"], str(image.get("kind") or image.get("detail") or "OK")
        )
    )
    return checks


def run_doctor() -> None:
    try:
        config = load_config(demo=False)
        checks = asyncio.run(run_checks(config))
    except ConfigurationError as exc:
        print(str(exc))
        print("Configuration: NOT CONFIGURED (run storyloom demo or open /setup)")
        checks = [_check_python()]
        try:
            data_check = _check_data(StoryConfig())
            checks.append(data_check)
        except Exception as exc:
            checks.append(Check("Data directory", False, type(exc).__name__))
    failed = False
    for check in checks:
        state = "OK" if check.ok else "FAIL"
        failed |= not check.ok
        print(f"[{state}] {check.name}: {check.detail}")
    if failed:
        raise SystemExit(1)
