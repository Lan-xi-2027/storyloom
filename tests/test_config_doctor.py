import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from storyloom.app import create_app
from storyloom.cli import build_parser
from storyloom.config import (
    ConfigurationError,
    LLMConfig,
    StoryConfig,
    discover_config,
    is_loopback_host,
    load_config,
    resolve_workflow_path,
)
from storyloom.doctor import run_checks
from storyloom.i18n import catalog, negotiate, translate
from tests.test_bootstrap import demo_config


def test_config_discovery_explicit_environment_and_packaged_workflow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    explicit = tmp_path / "custom.toml"
    explicit.write_text("[app]\nport = 9000\n", encoding="utf-8")
    assert discover_config(explicit) == explicit
    environment = tmp_path / "environment.toml"
    environment.write_text("[app]\nport = 9001\n", encoding="utf-8")
    monkeypatch.setenv("STORYLOOM_CONFIG", str(environment))
    config = load_config()
    assert config.app.port == 9001
    assert config.source_path == environment
    assert resolve_workflow_path(config).name == "sdxl_txt2img.json"
    assert resolve_workflow_path(config).is_file()


def test_config_validation_reports_field_and_safe_value(tmp_path, monkeypatch):
    path = tmp_path / "bad.toml"
    path.write_text("[app]\nport = 70000\n", encoding="utf-8")
    with pytest.raises(ConfigurationError) as error:
        load_config(path)
    assert "app.port" in str(error.value)
    assert "70000" in str(error.value)
    with pytest.raises(ValueError, match="valid environment variable"):
        LLMConfig(api_key_env="BAD-NAME")
    with pytest.raises(ValueError, match="unknown preset"):
        LLMConfig(preset="unknown")


def test_config_rejects_secret_headers_urls_and_missing_model():
    with pytest.raises(ValueError, match="may contain a secret"):
        LLMConfig(extra_headers={"Authorization": "Bearer should-not-be-here"})
    with pytest.raises(ValueError, match="credentials in URLs"):
        StoryConfig.model_validate({"llm": {"base_url": "https://user:pass@example.invalid"}})
    with pytest.raises(ValueError, match=r"llm\.model"):
        StoryConfig.model_validate(
            {"configured": True, "llm": {"base_url": "http://127.0.0.1:1234", "model": ""}}
        )


def test_public_config_never_returns_key_value(monkeypatch):
    monkeypatch.setenv("TEST_STORYLOOM_PUBLIC_KEY", "sensitive-test-value")
    config = StoryConfig.model_validate({"llm": {"api_key_env": "TEST_STORYLOOM_PUBLIC_KEY"}})
    public = str(config.public_dict())
    assert "sensitive-test-value" not in public
    assert str(config.data_dir) not in public
    assert config.public_dict()["app"]["data_dir"] == "./data"
    assert config.public_dict()["llm"]["api_key_configured"] is True


def test_loopback_and_i18n():
    assert is_loopback_host("127.0.0.1") is True
    assert is_loopback_host("localhost") is True
    assert is_loopback_host("0.0.0.0") is False
    assert negotiate("auto", "zh-CN,zh;q=0.9") == "zh-CN"
    assert negotiate("auto", "en-US") == "en-US"
    assert translate("provider.http", "en-US", status=500) == "The provider returned HTTP 500."
    assert catalog("unknown") == catalog("en-US")


def test_doctor_and_cli_demo(tmp_path):
    config = demo_config(tmp_path)
    checks = asyncio.run(run_checks(config))
    assert len(checks) == 5
    assert all(check.ok for check in checks)
    parser = build_parser()
    assert parser.parse_args([]).command is None
    assert parser.parse_args(["doctor"]).command == "doctor"
    assert parser.parse_args(["demo"]).command == "demo"


def test_setup_connection_and_save_round_trip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with TestClient(create_app(demo_config(tmp_path / "runtime"))) as client:
        payload = {
            "app": {"language": "zh-CN", "data_dir": "./data"},
            "llm": {"provider": "demo", "model": "local-demo"},
            "image": {"provider": "none"},
            "promptlab": {},
        }
        assert client.post("/api/setup/test/llm", json=payload).status_code == 200
        assert client.post("/api/setup/test/image", json=payload).status_code == 200
        assert client.post("/api/setup/models", json=payload).json()["models"] == ["local-demo"]
        saved = client.post("/api/setup", json=payload)
        assert saved.status_code == 200, saved.text
        assert Path("config.toml").is_file()
        content = Path("config.toml").read_text(encoding="utf-8")
        assert "api_key_env" in content
        assert "STORYLOOM_LLM_API_KEY" in content
        assert client.post("/api/setup", json=payload).status_code == 409
        assert saved.json()["restart_required"] is True
        assert client.app.state.config.app.demo_mode is True
        assert client.get("/api/health").json()["demo"] is True
