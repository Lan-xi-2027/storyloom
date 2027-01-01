"""Configuration discovery, validation, and secret handling."""

from __future__ import annotations

import os
import re
import socket
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib

PROJECT_ROOT = Path(__file__).resolve().parents[2]
LLM_PRESETS: dict[str, str] = {
    "openai": "https://api.openai.com",
    "moonshot": "https://api.moonshot.cn",
    "deepseek": "https://api.deepseek.com",
    "openrouter": "https://openrouter.ai/api",
    "siliconflow": "https://api.siliconflow.cn",
    "dashscope": "https://dashscope.aliyuncs.com/compatible-mode",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
    "anthropic": "https://api.anthropic.com",
    "ollama": "http://127.0.0.1:11434",
    "llamacpp": "http://127.0.0.1:8080",
    "lmstudio": "http://127.0.0.1:1234",
    "custom": "",
}
SENSITIVE_WORDS = re.compile(r"(?i)(authorization|api[-_]?key|token|secret|bearer)")


class ConfigurationError(ValueError):
    """A readable configuration error with exact fields and safe values."""


class AppConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    language: Literal["auto", "zh-CN", "en-US"] = "auto"
    data_dir: str = "./data"
    demo_mode: bool = False


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["openai_compatible", "anthropic", "demo"] = "openai_compatible"
    preset: str = "custom"
    base_url: str = ""
    chat_path: str = ""
    model: str = ""
    api_key_env: str = "STORYLOOM_LLM_API_KEY"
    auth_header: str = "Authorization"
    extra_headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, ge=1, le=3600)
    max_tokens: int = Field(default=4096, ge=1, le=200000)

    @field_validator("preset")
    @classmethod
    def known_preset(cls, value: str) -> str:
        if value not in LLM_PRESETS:
            raise ValueError(f"unknown preset; choose one of {', '.join(LLM_PRESETS)}")
        return value

    @field_validator("api_key_env")
    @classmethod
    def safe_environment_name(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", value):
            raise ValueError("must be a valid environment variable name")
        return value

    @field_validator("extra_headers")
    @classmethod
    def reject_secret_values(cls, value: dict[str, str]) -> dict[str, str]:
        for key, header_value in value.items():
            if SENSITIVE_WORDS.search(key) or SENSITIVE_WORDS.search(header_value):
                raise ValueError(
                    f"header {key!r} may contain a secret; use api_key_env or a non-secret header"
                )
        return value

    @property
    def resolved_base_url(self) -> str:
        base = self.base_url or LLM_PRESETS[self.preset]
        if not base and self.provider == "anthropic":
            base = LLM_PRESETS["anthropic"]
        return base.rstrip("/")

    @property
    def resolved_chat_path(self) -> str:
        path = self.chat_path.strip() or "/v1/chat/completions"
        return path if path.startswith("/") else f"/{path}"


class ImageConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal["none", "comfyui", "a1111", "openai", "demo"] = "none"
    # When provider is "none", probe local ComfyUI (127.0.0.1:8188) and A1111
    # (127.0.0.1:7860) automatically. Set false to keep image generation off.
    auto_detect: bool = True
    base_url: str = ""
    api_prefix: str = ""
    workflow: str = "presets/workflows/sdxl_txt2img.json"
    # Empty means auto-detect from the workflow. Explicit NODE.INPUT entries
    # override the detected ones when they exist in the workflow.
    bindings: dict[str, str] = Field(default_factory=dict)
    # Checkpoint / model override. ComfyUI: ckpt_name in the workflow; A1111:
    # sd_model_checkpoint; OpenAI-compatible: request model.
    model: str = ""
    timeout_seconds: int = Field(default=300, ge=1, le=3600)
    steps: int = Field(default=25, ge=1, le=200)
    cfg: float = Field(default=7.0, ge=0, le=50)
    sampler: str = "Euler a"

    @field_validator("base_url")
    @classmethod
    def normalize_base_url(cls, value: str) -> str:
        value = value.strip()
        if value and "://" not in value:
            value = f"http://{value}"
        return value.rstrip("/")


class PromptlabConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_language: Literal["en"] = "en"
    translation_language: str = "zh-CN"
    max_tokens_warn: int = Field(default=600, ge=1)
    show_translation: bool = True


class StoryConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    app: AppConfig = Field(default_factory=AppConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    image: ImageConfig = Field(default_factory=ImageConfig)
    promptlab: PromptlabConfig = Field(default_factory=PromptlabConfig)
    source_path: Path | None = Field(default=None, exclude=True)
    configured: bool = Field(default=False, exclude=True)

    @model_validator(mode="after")
    def validate_urls(self) -> StoryConfig:
        if self.app.demo_mode:
            self.configured = True
        if self.configured and not self.app.demo_mode and self.llm.provider != "demo":
            if not self.llm.resolved_base_url:
                raise ValueError(
                    "llm.base_url: current value is empty; set a URL or choose a preset"
                )
            if not self.llm.model.strip():
                raise ValueError("llm.model: current value is empty; a model name is required")
        if self.llm.resolved_base_url:
            _validate_http_url(self.llm.resolved_base_url, "llm.base_url")
        if self.image.provider in {"comfyui", "a1111", "openai"}:
            _validate_http_url(self.image.base_url, "image.base_url", required=True)
        return self

    @property
    def data_dir(self) -> Path:
        path = Path(self.app.data_dir).expanduser()
        if not path.is_absolute():
            base = self.source_path.parent if self.source_path else Path.cwd()
            path = base / path
        return path.resolve()

    def public_dict(self) -> dict[str, Any]:
        """Return configuration without filesystem source paths or secret values."""
        data = self.model_dump(exclude={"source_path", "configured"})
        data["app"]["data_dir"] = "./data"
        data["llm"]["api_key_configured"] = bool(os.environ.get(self.llm.api_key_env))
        data["app"]["non_loopback_warning"] = not is_loopback_host(self.app.host)
        return data


def _validate_http_url(value: str, field: str, required: bool = False) -> None:
    if not value and required:
        raise ValueError(f"{field}: current value is empty; an HTTP(S) URL is required")
    if not value:
        return
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{field}: current value {value!r} is not a valid HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError(f"{field}: credentials in URLs are not allowed; use environment variables")


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return socket.getaddrinfo(host, None)[0][4][0].startswith("127.")
    except socket.gaierror:
        return host == "::1"


def discover_config(explicit: str | Path | None = None) -> Path | None:
    candidates = [
        Path(explicit).expanduser() if explicit else None,
        Path(os.environ["STORYLOOM_CONFIG"]).expanduser()
        if os.environ.get("STORYLOOM_CONFIG")
        else None,
        Path.cwd() / "config.toml",
        Path.home() / ".config" / "storyloom" / "config.toml",
    ]
    for candidate in candidates:
        if candidate is not None and candidate.is_file():
            return candidate.resolve()
    return None


def _format_validation_error(exc: ValidationError) -> str:
    details = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error["loc"]) or "config"
        value = error.get("input", "")
        safe_value = "<redacted>" if SENSITIVE_WORDS.search(location) else repr(value)
        details.append(f"{location}: {error['msg']}; current value: {safe_value}")
    return "Configuration validation failed:\n- " + "\n- ".join(details)


def load_config(
    explicit: str | Path | None = None, *, demo: bool = False, allow_missing: bool = True
) -> StoryConfig:
    load_dotenv(Path.cwd() / ".env", override=False)
    path = discover_config(explicit)
    raw: dict[str, Any] = {}
    if path:
        try:
            with path.open("rb") as handle:
                raw = tomllib.load(handle)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigurationError(f"Invalid TOML in {path.name}: {exc}") from exc
    elif not allow_missing and not demo:
        raise ConfigurationError(
            "No configuration found. Run storyloom and open /setup, or set STORYLOOM_CONFIG."
        )
    if demo:
        raw = {
            "app": {
                "host": raw.get("app", {}).get("host", "127.0.0.1"),
                "port": raw.get("app", {}).get("port", 8765),
                "language": raw.get("app", {}).get("language", "auto"),
                "data_dir": raw.get("app", {}).get("data_dir", "./data"),
                "demo_mode": True,
            },
            "llm": {"provider": "demo", "model": "local-demo"},
            "image": {"provider": "demo"},
            "promptlab": raw.get("promptlab", {}),
        }
    try:
        config = StoryConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigurationError(_format_validation_error(exc)) from exc
    except ValueError as exc:
        raise ConfigurationError(str(exc)) from exc
    config.source_path = path
    config.configured = bool(path) or demo
    return config


def resolve_workflow_path(config: StoryConfig) -> Path:
    path = Path(config.image.workflow).expanduser()
    if path.is_absolute():
        return path.resolve()
    packaged = Path(__file__).parent / "resources" / "workflows" / path.name
    candidates = [Path.cwd() / path, PROJECT_ROOT / path, packaged]
    if config.source_path:
        candidates.insert(0, config.source_path.parent / path)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return candidates[0].resolve()
